"""Object modification, transform, grouping, attribute, record, and layer management tools (17 tools)."""

from __future__ import annotations

from typing import Any

from ..standards import guard_reserved_layers
from . import safe_command


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_select_objects(uuids: list[str], add: bool = False) -> dict[str, Any]:
        """Replace the current selection (or add to it when add=True) with the objects given by UUIDs."""
        return safe_command("select_objects", {"uuids": uuids, "add": add}, wrap_undo=False)

    @tool
    def vw_move_objects(
        uuids: list[str],
        dx: float = 0.0,
        dy: float = 0.0,
        dz: float | None = None,
    ) -> dict[str, Any]:
        """Move objects by (dx, dy) in 2D, or (dx, dy, dz) in 3D when dz is provided."""
        return safe_command(
            "move_objects",
            {"uuids": uuids, "dx": dx, "dy": dy, "dz": dz},
            undo_name="AI: Move Objects",
            wrap_undo=True,
        )

    @tool
    def vw_rotate_objects(
        uuids: list[str],
        cx: float,
        cy: float,
        angle: float,
    ) -> dict[str, Any]:
        """Rotate objects about pivot (cx, cy) by angle degrees counter-clockwise."""
        return safe_command(
            "rotate_objects",
            {"uuids": uuids, "cx": cx, "cy": cy, "angle": angle},
            undo_name="AI: Rotate Objects",
            wrap_undo=True,
        )

    @tool
    def vw_scale_objects(
        uuids: list[str],
        scale_x: float | None = None,
        scale_y: float | None = None,
        factor: float | None = None,
        cx: float | None = None,
        cy: float | None = None,
        scale_text: bool = False,
    ) -> dict[str, Any]:
        """Scale objects by (scale_x, scale_y) or uniform `factor` about (cx, cy) (defaults to each object's bbox centre)."""
        if scale_x is None and factor is None:
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": "Provide scale_x or factor"},
            }
        return safe_command(
            "scale_objects",
            {
                "uuids": uuids,
                "scale_x": scale_x,
                "scale_y": scale_y,
                "factor": factor,
                "cx": cx,
                "cy": cy,
                "scale_text": scale_text,
            },
            undo_name="AI: Scale Objects",
            wrap_undo=True,
        )

    @tool
    def vw_mirror_objects(
        uuids: list[str],
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        duplicate: bool = False,
    ) -> dict[str, Any]:
        """Mirror objects across the line from (x1, y1) to (x2, y2). Pass duplicate=True to keep originals."""
        return safe_command(
            "mirror_objects",
            {"uuids": uuids, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "duplicate": duplicate},
            undo_name="AI: Mirror Objects",
            wrap_undo=True,
        )

    @tool
    def vw_duplicate_objects(
        uuids: list[str],
        dx: float = 0.0,
        dy: float = 0.0,
        count: int = 1,
    ) -> dict[str, Any]:
        """Duplicate objects by offset (dx, dy), optionally `count` times in sequence."""
        return safe_command(
            "duplicate_objects",
            {"uuids": uuids, "dx": dx, "dy": dy, "count": count},
            undo_name="AI: Duplicate Objects",
            wrap_undo=True,
        )

    @tool
    def vw_delete_objects(uuids: list[str]) -> dict[str, Any]:
        """Delete objects by UUID. Layers, symbol definitions, and objects on the reserved existing-situation layer are protected."""
        return safe_command(
            "delete_objects",
            {"uuids": uuids},
            undo_name="AI: Delete Objects",
            wrap_undo=True,
        )

    @tool
    def vw_group_objects(
        uuids: list[str],
        class_name: str | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Group the specified objects (by UUID) into a single Vectorworks Group."""
        if not uuids:
            return {"ok": False, "error": {"code": "invalid_params", "message": "uuids list is empty"}}
        return safe_command(
            "group_objects",
            {"uuids": uuids, "class": class_name, "name": name},
            undo_name="AI: Group Objects",
            wrap_undo=True,
        )

    @tool
    def vw_ungroup_objects(uuids: list[str]) -> dict[str, Any]:
        """Ungroup one or more Group objects by UUID and return the resulting child UUIDs."""
        return safe_command(
            "ungroup_objects",
            {"uuids": uuids},
            undo_name="AI: Ungroup Objects",
            wrap_undo=True,
        )

    @tool
    def vw_set_class(uuids: list[str], class_name: str) -> dict[str, Any]:
        """Assign a class (created automatically if missing) to the specified objects."""
        return safe_command(
            "set_class",
            {"uuids": uuids, "class": class_name},
            undo_name=f"AI: Set Class {class_name}",
            wrap_undo=True,
        )

    @tool
    def vw_set_attributes(
        uuids: list[str] | None = None,
        uuid: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        fill_rgb: list[int] | None = None,
        fill_back_rgb: list[int] | None = None,
        fill_pattern: int | None = None,
        no_fill: bool | None = None,
        pen_rgb: list[int] | None = None,
        pen_back_rgb: list[int] | None = None,
        line_weight: int | None = None,
        line_weight_mm: float | None = None,
        line_style_index: int | None = None,
        opacity: int | None = None,
        pen_opacity: int | None = None,
        fill_opacity: int | None = None,
        by_class: bool | None = None,
    ) -> dict[str, Any]:
        """Set graphic attributes (fill, pen, line weight, line style, opacity, by_class, name, class) on objects."""
        if not uuid and not uuids:
            return {"ok": False, "error": {"code": "invalid_params", "message": "Provide uuid or uuids"}}
        return safe_command(
            "set_attributes",
            {
                "uuid": uuid,
                "uuids": uuids,
                "class": class_name,
                "name": name,
                "fill_rgb": fill_rgb,
                "fill_back_rgb": fill_back_rgb,
                "fill_pattern": fill_pattern,
                "no_fill": no_fill,
                "pen_rgb": pen_rgb,
                "pen_back_rgb": pen_back_rgb,
                "line_weight": line_weight,
                "line_weight_mm": line_weight_mm,
                "line_style_index": line_style_index,
                "opacity": opacity,
                "pen_opacity": pen_opacity,
                "fill_opacity": fill_opacity,
                "by_class": by_class,
            },
            undo_name="AI: Set Attributes",
            wrap_undo=True,
        )

    @tool
    def vw_set_record_field(
        record: str,
        uuids: list[str] | None = None,
        uuid: str | None = None,
        field: str | None = None,
        value: Any = None,
        fields: dict[str, Any] | None = None,
        create_if_missing: bool = False,
    ) -> dict[str, Any]:
        """Attach a record format (creating text fields if create_if_missing=True) and set field value(s) on objects."""
        if not uuid and not uuids:
            return {"ok": False, "error": {"code": "invalid_params", "message": "Provide uuid or uuids"}}
        if field is None and not fields:
            return {"ok": False, "error": {"code": "invalid_params", "message": "Provide field/value or fields dict"}}
        return safe_command(
            "set_record_field",
            {
                "record": record,
                "uuid": uuid,
                "uuids": uuids,
                "field": field,
                "value": value,
                "fields": fields,
                "create_if_missing": create_if_missing,
            },
            undo_name=f"AI: Set Record {record}",
            wrap_undo=True,
        )

    @tool
    def vw_setup_layer(
        name: str,
        kind: str = "design",
        scale: float | None = None,
        elevation: float | None = None,
        thickness: float | None = None,
        sheet_title: str | None = None,
        dpi: float | None = None,
        page_size: str | None = None,
        page_width_mm: float | None = None,
        page_height_mm: float | None = None,
        orientation: str | None = None,
        activate: bool = False,
    ) -> dict[str, Any]:
        """Create (if missing) and configure a design layer or sheet layer.
        For design layers: scale (e.g. 50 for 1:50), elevation, thickness (in document units).
        For sheet layers: sheet_title, dpi, page_size (A0-A4, ARCH C/D/E, or WxH mm),
        page_width_mm/page_height_mm, orientation ('landscape' or 'portrait').
        Refuses the reserved '00 Existing Situation' layer."""
        guard = guard_reserved_layers(name)
        if guard:
            return guard
        return safe_command(
            "setup_layer",
            {
                "name": name,
                "kind": kind,
                "scale": scale,
                "elevation": elevation,
                "thickness": thickness,
                "sheet_title": sheet_title,
                "dpi": dpi,
                "page_size": page_size,
                "page_width_mm": page_width_mm,
                "page_height_mm": page_height_mm,
                "orientation": orientation,
                "activate": activate,
            },
            undo_name=f"AI: Setup Layer {name}",
            wrap_undo=True,
        )

    @tool
    def vw_show_layer(
        layer: str,
        select_all: bool = True,
        fit: bool = True,
    ) -> dict[str, Any]:
        """Make a layer visible and active, optionally selecting all objects on it and fitting the view."""
        return safe_command(
            "show_layer",
            {"layer": layer, "select_all": select_all, "fit": fit},
            wrap_undo=False,
        )

    @tool
    def vw_move_layer_content(
        from_layer: str,
        to_layer: str,
        only_classes: list[str] | None = None,
        delete_from_if_empty: bool = False,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Move top-level objects from `from_layer` to `to_layer` while preserving stacking order.
        Refuses writes/deletes on the reserved '00 Existing Situation' layer."""
        guard = guard_reserved_layers(from_layer, to_layer)
        if guard:
            return guard
        return safe_command(
            "move_layer_content",
            {
                "from_layer": from_layer,
                "to_layer": to_layer,
                "only_classes": only_classes,
                "delete_from_if_empty": delete_from_if_empty,
            },
            undo_name=f"AI: Move Layer Content {from_layer} -> {to_layer}",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_move_in_regions(
        from_layer: str,
        regions: list[dict[str, Any]],
        dry_run: bool = True,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Sort top-level objects on `from_layer` into target layers by bbox-centre region and class rules.
        regions: [{"name": str, "bbox": [x1,y1,x2,y2], "default": target_layer, "by_class": [{"match": substr, "layer": target}]}].
        DRY RUN BY DEFAULT: inspect the summary first, then pass dry_run=False to execute."""
        guard = guard_reserved_layers(from_layer)
        if guard:
            return guard
        for r in regions:
            g = guard_reserved_layers(r.get("default"))
            if g:
                return g
            for bc in r.get("by_class") or []:
                g = guard_reserved_layers(bc.get("layer"))
                if g:
                    return g
        res = safe_command(
            "move_in_regions",
            {"from_layer": from_layer, "regions": regions, "dry_run": dry_run},
            undo_name=f"AI: Move In Regions ({from_layer})",
            wrap_undo=not dry_run,
            timeout_ms=timeout_ms,
        )
        if res.get("ok") and dry_run:
            res["note"] = "dry run: nothing was changed; repeat with dry_run=False to apply"
        return res

    @tool
    def vw_copy_architecture(
        layers: list[str],
        furniture_patterns: list[str] | None = None,
        gap_ratio: float = 0.1,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Duplicate everything on the given layer(s) EXCEPT furniture classes (and prune furniture inside groups),
        shifting the clean architectural base copy to the right by source width + gap_ratio * width."""
        if not layers:
            return {"ok": False, "error": {"code": "invalid_params", "message": "Provide at least one layer"}}
        guard = guard_reserved_layers(*layers)
        if guard:
            return guard
        return safe_command(
            "copy_architecture",
            {"layers": layers, "furniture_patterns": furniture_patterns, "gap_ratio": gap_ratio},
            undo_name="AI: Copy Architecture",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    return tools
