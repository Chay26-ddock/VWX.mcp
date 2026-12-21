"""Door & window tools (3): list them, insert one into a wall, change their sizes and fields (also in walls)."""

from __future__ import annotations

from typing import Any

from . import safe_command, safe_native


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_list_openings(
        kind: str | None = None,
        layer: str | None = None,
        include_fields: list[str] | None = None,
    ) -> dict[str, Any]:
        """Read-only. List Door and Window objects, including those inserted in walls: uuid, kind,
        `id` (IDLabel), `width`/`height` as floats in document units, layer, class, `in_wall`,
        `wall_uuid`, location and rotation, plus counts per kind. `kind` 'door' or 'window' filters;
        `include_fields` adds record fields (e.g. 'Config', 'IDPrefix', 'Elevation', 'SillHeight')."""
        return safe_command(
            "list_openings",
            {"kind": kind, "layer": layer, "include_fields": include_fields or []},
            wrap_undo=False,
        )

    @tool
    def vw_insert_opening(
        kind: str,
        wall_uuid: str,
        offset: float,
        width: float | None = None,
        height: float | None = None,
        id_label: str | None = None,
        elevation: float = 0.0,
        flip: bool = False,
        right_side: bool = False,
        class_name: str | None = None,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert a new Door or Window into a straight wall (one undo step). `kind` 'door'/'window';
        `offset` is the distance along the wall from its start point to the opening's centre, and
        `elevation` the height of its bottom, both in document units. `width`/`height` set the door
        width/height or the window overall width/height; `id_label` sets its ID tag. `flip` and
        `right_side` turn the swing/orientation. Get wall uuids from vw_get_selection or
        vw_inventory. Needs Vectorworks MCP plugin 3.6.0 or newer loaded in Vectorworks."""
        args = {
            "kind": kind,
            "wall_uuid": wall_uuid,
            "offset": offset,
            "width": width,
            "height": height,
            "id_label": id_label,
            "elevation": elevation,
            "flip": flip,
            "right_side": right_side,
            "class_name": class_name,
            "fields": fields or {},
        }
        res = safe_native(
            "insert_opening",
            {"args": {k: v for k, v in args.items() if v is not None}, "undo_name": f"MCP: insert {kind}"},
        )
        message = str((res.get("error") or {}).get("message", ""))
        if not res.get("ok", True) and "Unknown method" in message:
            res["hint"] = (
                "The Vectorworks MCP plugin loaded in Vectorworks is older than 3.6.0. "
                "Install the new plugin and restart Vectorworks."
            )
        return res

    @tool
    def vw_set_opening_fields(
        uuids: list[str],
        width: float | None = None,
        height: float | None = None,
        id_label: str | None = None,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Change doors/windows (one undo step): `width`/`height` in document units, `id_label` on
        exactly one, or other record `fields` (unknown names are refused). A door/window that is
        inside a wall is resized by replacing it with a copy at the new size in the same place
        (same fields, class, records, height and swing); the copy has a NEW uuid, listed in
        `replaced` as old_uuid -> new_uuid. A window keeps its sill height. Resizing in-wall objects
        needs Vectorworks MCP plugin 3.7.0 or newer. Confirm with vw_list_openings."""
        args = {"uuids": uuids, "width": width, "height": height, "id_label": id_label, "fields": fields or {}}
        res = safe_native(
            "edit_openings",
            {"args": {k: v for k, v in args.items() if v is not None}, "undo_name": "MCP: edit doors/windows"},
        )
        message = str((res.get("error") or {}).get("message", ""))
        if res.get("ok", True) or "Unknown method" not in message:
            return res
        # Plugin older than 3.7.0: the Python command still does everything except resizing
        # objects inside walls, which it refuses with an explanation.
        res = safe_command("set_opening_fields", args, undo_name="MCP: edit doors/windows", wrap_undo=True)
        res["hint"] = (
            "The Vectorworks MCP plugin loaded in Vectorworks is older than 3.7.0, so doors/windows "
            "inside walls cannot be resized. Install the new plugin and restart Vectorworks."
        )
        return res

    return tools
