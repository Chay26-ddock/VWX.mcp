"""Space (room) tools (3): list spaces with numeric areas, create a space, edit space fields."""

from __future__ import annotations

from typing import Any

from . import safe_command


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_list_spaces(layer: str | None = None, include_fields: list[str] | None = None) -> dict[str, Any]:
        """Read-only. List Space (room) objects: uuid, name, number, layer, class, `area_m2` and
        `perimeter_m` (floats computed from the boundary), Vectorworks' own `area_text`/`gross_area_text`
        (locale-formatted, e.g. '8,25m²'), plus `total_area_m2` and `area_m2_by_layer`.
        `layer` limits the list to one design layer; `include_fields` adds Space record fields such as
        'Description', 'Finish Floor', 'Occupancy', '11_Space Name Cust'."""
        return safe_command(
            "list_spaces", {"layer": layer, "include_fields": include_fields or []}, wrap_undo=False
        )

    @tool
    def vw_create_space(
        points: list[list[float]],
        name: str | None = None,
        number: str | None = None,
        layer: str | None = None,
        class_name: str | None = None,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a Space (room) from a closed outline (one undo step). `points` [[x, y], ...] in
        document units, at least 3, not repeating the first point. `layer` should be a design layer
        (default: the active layer). Returns the new uuid and its `area_m2`. Heights follow the
        layer/story and cannot be set here; `fields` sets other Space record fields."""
        return safe_command(
            "create_space",
            {
                "points": points,
                "name": name,
                "number": number,
                "layer": layer,
                "class_name": class_name,
                "fields": fields or {},
            },
            undo_name=f"MCP: create space {name or ''}".rstrip(),
            wrap_undo=True,
        )

    @tool
    def vw_set_space_fields(
        uuids: list[str],
        name: str | None = None,
        number: str | None = None,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Rename / renumber a Space, or set Space record fields on one or more Spaces (one undo step).
        `name`/`number` need exactly one uuid. `fields` e.g. {"Description": "Open office"};
        unknown, computed (Area, 11_Number) and height fields are refused with a message.
        Vectorworks recalculates some other fields itself (e.g. 'Occupancy' is an occupancy type),
        so confirm with vw_list_spaces(include_fields=[...]) after the call; areas update then too."""
        return safe_command(
            "set_space_fields",
            {"uuids": uuids, "name": name, "number": number, "fields": fields or {}},
            undo_name="MCP: edit spaces",
            wrap_undo=True,
        )

    return tools
