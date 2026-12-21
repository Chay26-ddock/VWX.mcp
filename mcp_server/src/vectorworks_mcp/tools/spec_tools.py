"""Drawing-spec tools (3): check a spec, preview it as SVG, and draw it with native objects."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .. import spec as specmod
from . import safe_command, safe_native

PREVIEW_DIR = Path.home() / ".vectorworks-mcp" / "previews"

_SPEC_HELP = """
Spec format (version 1): {"units": "mm", "layer": "<design layer>", "origin": [x, y],
"elements": [...], "questions": [...]}. Points are [x, y]. Element kinds and their fields:
line p1 p2 | rect p1 p2 [angle] | rrect p1 p2 radius [angle] | circle center radius |
arc center radius start sweep (degrees, counter-clockwise) | oval p1 p2 [angle] |
poly points [closed] [fillet_radius] (points may be {x, y, type: arc|bezier|cubic|radius, radius}) |
hatch hatch(name) + points or p1 p2 | wall p1 p2 [thickness] [height] [style] |
door / window wall(<wall id>) offset(along the wall, start to centre) [width] [height] [elevation]
[flip] [right_side] [id_label] | symbol name at [rotation] [mirror] | space points [name] [number] |
text at text [size] [style] [angle] [wrap_width] | dimension p1 p2 [offset (signed, + = left of p1->p2)]
[orient] | region op(union|subtract|intersect|offset) of([ids]) [distance] [smooth_corners] [keep_originals].
Every element: id, class, confidence (0-1), note, fill_rgb, no_fill, pen_rgb, line_weight_mm, by_class,
hatch (hatch name; closed shapes only, not together with fill_rgb/no_fill), line_type (line type name,
e.g. dashed hidden lines, centre lines), start_marker / end_marker / marker_size_mm (arrowheads; lines,
arcs, open polys).
Complex 2D: build outlines from native parts plus a region instead of tracing them. A plate with
two bolt holes = rect "p" + circles "h1", "h2" + {"kind": "region", "op": "subtract",
"of": ["p", "h1", "h2"], "hatch": "..."}. An L-shaped worktop = two rects + region union. A finish
or cavity line = region offset of a closed shape by `distance` (+ outward). Operands must come
earlier in `elements` and are used up by the region (put the hatch/class on the region)."""


def _context() -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(context from the open drawing, error result) -- one of them is None."""
    res = safe_command("spec_context", {}, wrap_undo=False)
    if not res.get("ok", True):
        return None, res
    res.pop("ok", None)
    return res, None


def _report(result: dict[str, Any]) -> dict[str, Any]:
    """A check result without the normalised spec (it can be long)."""
    return {k: v for k, v in result.items() if k != "spec"}


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        fn.__doc__ = (fn.__doc__ or "") + _SPEC_HELP
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_spec_check(spec: dict[str, Any], use_drawing: bool = True) -> dict[str, Any]:
        """Read-only. Check a drawing spec before drawing it. Errors (with a `fix` where possible)
        for: polylines or runs of lines that imitate a circle, arc or rectangle (draw the native
        shape instead); unknown layer, symbol, hatch, text or wall style names (with the nearest
        names in the drawing); doors/windows outside their wall; dimensions whose points are not on
        a drawn element; zero sizes and missing fields. Warnings: new classes, lines that continue
        each other, duplicates, guesses (confidence < 0.7). `use_drawing` False checks without
        Vectorworks (names are then not checked). Fix every error, then call vw_spec_preview."""
        ctx = None
        if use_drawing:
            ctx, err = _context()
            if err is not None:
                return err
        result = specmod.check(spec, ctx)
        return {"ok_to_apply": result["ok"], **_report(result)}

    @tool
    def vw_spec_preview(spec: dict[str, Any], path: str | None = None, use_drawing: bool = True) -> dict[str, Any]:
        """Read-only. Write an SVG preview of a drawing spec (walls grey, doors with swings,
        dimensions green, guesses orange; hover shows each element's id) and return its `path`
        plus the check result. Show the designer the preview (or describe it) and ask before
        vw_spec_apply. `path` defaults to ~/.vectorworks-mcp/previews/spec-<time>.svg."""
        ctx = None
        if use_drawing:
            ctx, err = _context()
            if err is not None:
                return err
        result = specmod.check(spec, ctx)
        if result["spec"] is None:
            return {"ok": False, **_report(result)}
        out = Path(path).expanduser() if path else PREVIEW_DIR / f"spec-{time.strftime('%Y%m%d-%H%M%S')}.svg"
        if out.suffix.lower() != ".svg":
            return {"ok": False, "error": {"code": "invalid_params", "message": "path must end in .svg"}}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(specmod.to_svg(result["spec"]), encoding="utf-8")
        return {"ok": True, "path": str(out), "ok_to_apply": result["ok"], **_report(result)}

    @tool
    def vw_spec_apply(
        spec: dict[str, Any],
        undo_name: str = "AI: Draw spec",
        timeout_ms: int = 120000,
    ) -> dict[str, Any]:
        """Draw a drawing spec in Vectorworks with native objects (walls, circles, arcs, rectangles,
        symbols, hatches, Spaces, text, design-layer dimensions, doors and windows). Only after the
        designer approved the preview. The spec is checked again first; nothing is drawn if it has
        errors. Everything except doors/windows is ONE undo step; each door/window inserted into a
        new wall is one more undo step (`undo_steps` in the result). Returns `ids` (spec id ->
        uuid) for later edits, `consumed` (spec ids merged into a region -> that region's id; they have
        no uuid of their own any more), and `draw_warnings` for elements drawn differently from the spec
        (for example a wall that could not get its thickness)."""
        ctx, err = _context()
        if err is not None:
            return err
        result = specmod.check(spec, ctx)
        if not result["ok"]:
            return {"ok": False, "drawn": False, "error": {"code": "spec_has_errors",
                    "message": "the spec has errors; nothing was drawn (see errors)"}, **_report(result)}
        norm = result["spec"]
        drawn, openings = specmod.split_for_apply(norm)
        ids: dict[str, str] = {}
        consumed: dict[str, str] = {}  # spec id -> region id that used it up
        errors: list[dict[str, Any]] = []
        draw_warnings: list[dict[str, Any]] = []
        undo_steps = 0
        if drawn:
            res = safe_command(
                "apply_spec",
                {"layer": norm["layer"], "elements": drawn},
                undo_name=undo_name,
                wrap_undo=True,
                timeout_ms=timeout_ms,
            )
            if not res.get("ok", True):
                return res
            ids.update(res.get("ids") or {})
            errors += res.get("errors") or []
            draw_warnings += [{"id": i.get("id"), "kind": i.get("kind"), "warnings": i["warnings"]}
                              for i in res.get("items") or [] if i.get("warnings")]
            consumed.update({i["id"]: i["consumed_by"] for i in res.get("items") or [] if i.get("consumed_by")})
            undo_steps += 1
        for op in openings:
            wall_uuid = ids.get(str(op["wall"]))
            if wall_uuid is None:
                errors.append({"id": op["id"], "kind": op["kind"],
                               "error": f"wall '{op['wall']}' was not drawn, so the {op['kind']} was skipped"})
                continue
            args = {
                "kind": op["kind"],
                "wall_uuid": wall_uuid,
                "offset": op["offset"],
                "width": op.get("width"),
                "height": op.get("height"),
                "id_label": op.get("id_label"),
                "elevation": op.get("elevation", 0.0),
                "flip": bool(op.get("flip", False)),
                "right_side": bool(op.get("right_side", False)),
                "class_name": op.get("class"),
            }
            res = safe_native(
                "insert_opening",
                {"args": {k: v for k, v in args.items() if v is not None},
                 "undo_name": f"{undo_name} ({op['kind']} {op['id']})"},
            )
            if res.get("ok", True) and res.get("uuid"):
                ids[op["id"]] = res["uuid"]
                undo_steps += 1
            else:
                errors.append({"id": op["id"], "kind": op["kind"],
                               "error": str((res.get("error") or {}).get("message", res))[:200]})
        return {
            "ok": not errors,
            "drawn": bool(ids),
            "layer": norm["layer"],
            "made": len(ids) + len(consumed),
            "requested": len(norm["elements"]),
            "ids": ids,
            "consumed": consumed,
            "errors": errors,
            "warnings": result["warnings"],
            "draw_warnings": draw_warnings,
            "undo_steps": undo_steps,
        }

    return tools
