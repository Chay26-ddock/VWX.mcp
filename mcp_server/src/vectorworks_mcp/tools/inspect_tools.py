"""Read-only scene inspection, spatial query, symbol census, statistics, and inventory tools (15 tools)."""

from __future__ import annotations

from typing import Any

from ..client import VWBridgeError, get_client
from ..stats import VALID_AREA_STANDARDS, compute_drawing_stats, list_snapshots
from . import safe_command


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_list_layers(include_details: bool = True) -> dict[str, Any]:
        """Read-only. List all layers with type (design/sheet), scale, visibility, and elevation."""
        return safe_command("list_layers", {"include_details": include_details}, wrap_undo=False)

    @tool
    def vw_list_classes(contains: str = "") -> dict[str, Any]:
        """Read-only. List all class names in the active document (optional case-insensitive substring filter)."""
        return safe_command("list_classes", {"contains": contains or None}, wrap_undo=False)

    @tool
    def vw_list_symbols(contains: str = "") -> dict[str, Any]:
        """Read-only. List all symbol definition names in the active document (optional substring filter)."""
        return safe_command("list_symbols", {"contains": contains or None}, wrap_undo=False)

    @tool
    def vw_get_selection(
        max_items: int = 500,
        include_records: bool = False,
        active_layer_only: bool = False,
    ) -> dict[str, Any]:
        """Read-only. Return currently selected objects with geometry, bbox, class, and optional attached records."""
        return safe_command(
            "get_selection",
            {
                "max_items": max_items,
                "include_records": include_records,
                "active_layer_only": active_layer_only,
            },
            wrap_undo=False,
        )

    @tool
    def vw_get_object_info(
        uuid: str | None = None,
        uuids: list[str] | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Read-only. Inspect one or more objects by UUID(s) or object name, including geometry, attributes, and records."""
        if not uuid and not uuids and not name:
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": "Provide uuid, uuids, or name"},
            }
        return safe_command(
            "get_object_info",
            {"uuid": uuid, "uuids": uuids, "name": name},
            wrap_undo=False,
        )

    @tool
    def vw_inventory(layers: list[str] | None = None, timeout_ms: int = 45000) -> dict[str, Any]:
        """Read-only. Summarize every top-level object grouped by class: type counts, layers, union bbox, and group children classes."""
        return safe_command("inventory", {"layers": layers}, wrap_undo=False, timeout_ms=timeout_ms)

    @tool
    def vw_layer_census(layers: list[str] | None = None, timeout_ms: int = 45000) -> dict[str, Any]:
        """Read-only. Per-layer census: type, scale, visibility, counts by 'class|type', symbols, groups, and content bbox."""
        return safe_command("layer_census", {"layers": layers}, wrap_undo=False, timeout_ms=timeout_ms)

    @tool
    def vw_read_window(
        windows: list[list[float]],
        layers: list[str] | None = None,
        skip_class_contains: list[str] | None = None,
        only_symbols: list[str] | None = None,
        only_types: list[str] | None = None,
        max_items: int = 4000,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. Spatial bbox-overlap query across layers and nested groups for windows [[x1, y1, x2, y2], ...].
        Extracts vertices for polygons/polylines/walls, wall thickness, and symbol location/rotation."""
        if not windows:
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": "Provide at least one window [x1, y1, x2, y2]"},
            }
        return safe_command(
            "read_window",
            {
                "windows": windows,
                "layers": layers,
                "skip_class_contains": skip_class_contains,
                "only_symbols": only_symbols,
                "only_types": only_types,
                "max_items": max_items,
            },
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_find_labels(
        layers: list[str] | None = None,
        min_x: float | None = None,
        max_items: int = 800,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. Find text objects and objects whose class mentions area/room/space on given layers (defaults to active layer)."""
        return safe_command(
            "find_labels",
            {"layers": layers, "min_x": min_x, "max_items": max_items},
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_find_texts(
        patterns: list[str] | None = None,
        layers: list[str] | None = None,
        top_level_only: bool = False,
        include_reserved: bool = False,
        max_items: int = 3000,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. Case-insensitive regex search across text objects returning centres, bboxes, classes, and strings."""
        return safe_command(
            "find_texts",
            {
                "patterns": patterns,
                "layers": layers,
                "top_level_only": top_level_only,
                "include_reserved": include_reserved,
                "max_items": max_items,
            },
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_count_symbols(layers: list[str] | None = None, timeout_ms: int = 45000) -> dict[str, Any]:
        """Read-only. Count placed symbol instances across layers and inside groups, grouped by symbol name."""
        return safe_command("count_symbols", {"layers": layers}, wrap_undo=False, timeout_ms=timeout_ms)

    @tool
    def vw_furniture_inventory(
        class_prefixes: list[str] | None = None,
        layers: list[str] | None = None,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. Furniture inventory matching NL-SfB class prefixes (default 79/82/89/73/81/83/86),
        reporting 3D dimensions, attached records, other symbols, and detected Space/Room objects."""
        return safe_command(
            "furniture_inventory",
            {"class_prefixes": class_prefixes, "layers": layers},
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_list_records(
        uuid: str | None = None,
        layers: list[str] | None = None,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. Return attached records for one object (`uuid`) or summarize all record formats in the document."""
        return safe_command(
            "list_records",
            {"uuid": uuid, "layers": layers},
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_drawing_stats(
        area_standard: str = "NEN 2580",
        planned_fte: int | None = None,
        gross_area_override: float | None = None,
        save_snapshot: bool = False,
        snapshot_label: str = "",
        layers: list[str] | None = None,
        max_items: int = 5000,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Read-only. Compute comprehensive 9-category architectural & interior drawing statistics
        (Space & Area, Capacity, FF&E, Finishes/Walls/Openings, Lighting/Power/Data, Sustainability,
        Model Health, Version Deltas, and per-metric Provenance). Optionally save a version snapshot."""
        if area_standard not in VALID_AREA_STANDARDS:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": f"Invalid area_standard '{area_standard}'. Allowed: {', '.join(VALID_AREA_STANDARDS)}",
                },
            }
        if planned_fte is not None and (isinstance(planned_fte, bool) or planned_fte <= 0):
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": "planned_fte must be a positive integer."},
            }
        if gross_area_override is not None and (isinstance(gross_area_override, bool) or gross_area_override <= 0):
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": "gross_area_override must be a positive number (m²)."},
            }

        args: dict[str, Any] = {"max_items": max_items}
        if layers:
            args["layers"] = layers
        try:
            raw = get_client().run_command("drawing_stats", args=args, wrap_undo=False, timeout_ms=timeout_ms)
        except VWBridgeError as exc:
            return exc.to_dict()

        report = compute_drawing_stats(
            raw,
            area_standard=area_standard,
            planned_fte=planned_fte,
            gross_area_override=gross_area_override,
            save_snapshot_flag=save_snapshot,
            snapshot_label=snapshot_label,
        )
        return {"ok": True, **report}

    @tool
    def vw_stats_history(doc_name: str | None = None) -> dict[str, Any]:
        """Read-only. Return saved drawing statistics snapshots for a document, or list all tracked documents."""
        return {"ok": True, **list_snapshots(doc_name)}

    return tools
