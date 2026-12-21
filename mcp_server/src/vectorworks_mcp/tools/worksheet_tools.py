"""Worksheet & schedule tools (5): list, read, create, edit cells, create a database schedule."""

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
    def vw_list_worksheets() -> dict[str, Any]:
        """Read-only. List every worksheet in the drawing: name, rows, cols, which rows are database
        rows (schedules), and whether it is placed on a layer."""
        return safe_command("list_worksheets", {}, wrap_undo=False)

    @tool
    def vw_read_worksheet(
        name: str,
        max_rows: int = 200,
        max_subrows: int = 500,
        include_formulas: bool = True,
        include_empty: bool = False,
        recalculate: bool = True,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Read-only. Read a worksheet as a table (rows/cols are 1-based). Database rows are expanded
        into `subrows`, one per matching object. Every number has a float `value` next to its display
        `text` (the text follows the user's locale, e.g. '0,33'), so use `value` for arithmetic.
        Recalculates first by default so the numbers are current."""
        return safe_command(
            "read_worksheet",
            {
                "name": name,
                "max_rows": max_rows,
                "max_subrows": max_subrows,
                "include_formulas": include_formulas,
                "include_empty": include_empty,
                "recalculate": recalculate,
            },
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_create_worksheet(
        name: str,
        rows: int = 10,
        cols: int = 5,
        cells: list[dict[str, Any]] | None = None,
        place_at: list[float] | None = None,
    ) -> dict[str, Any]:
        """Create a new worksheet (one undo step). `cells` is a list of {row, col, value}; rows/cols
        are 1-based and a string value starting with '=' is a formula (e.g. '=SUM(B2..B9)').
        `place_at` [x, y] (document units) also places it on the active layer. Fails if the name is
        already used. For a list of objects (door schedule, furniture list) use vw_create_schedule."""
        return safe_command(
            "create_worksheet",
            {"name": name, "rows": rows, "cols": cols, "cells": cells or [], "place_at": place_at},
            undo_name=f"MCP: create worksheet {name}",
            wrap_undo=True,
        )

    @tool
    def vw_set_worksheet_cells(
        name: str,
        cells: list[dict[str, Any]],
        add_rows: int = 0,
    ) -> dict[str, Any]:
        """Write cells in an existing worksheet (one undo step). `cells`: [{row, col, value}], 1-based;
        '=' starts a formula; value null clears the cell; col 0 of a row sets its database criteria,
        e.g. "=DATABASE((T=SYMBOL))". `add_rows` appends empty rows first."""
        return safe_command(
            "set_worksheet_cells",
            {"name": name, "cells": cells, "add_rows": add_rows},
            undo_name=f"MCP: edit worksheet {name}",
            wrap_undo=True,
        )

    @tool
    def vw_create_schedule(
        name: str,
        criteria: str,
        columns: list[dict[str, str]],
        title: str | None = None,
        place_at: list[float] | None = None,
    ) -> dict[str, Any]:
        """Create a schedule worksheet (one undo step): an optional title row, a header row, and one
        database row that lists every object matching `criteria` and stays live as the drawing changes.

        criteria (Vectorworks syntax): "(PON='Door')", "(PON='Window')", "(T=SYMBOL)",
        "((PON='Space') & (L='Ground Floor'))", "(R IN ['Furniture'])".
        columns: [{"header": "Name", "formula": "=N"}, {"header": "Width", "formula": "=('Door'.'Width')"},
        {"header": "Area", "formula": "=AREA"}, {"header": "Class", "formula": "=C"}, {"header": "Layer", "formula": "=L"}].
        Returns objects_matched; read the rows back with vw_read_worksheet."""
        return safe_command(
            "create_schedule",
            {"name": name, "criteria": criteria, "columns": columns, "title": title, "place_at": place_at},
            undo_name=f"MCP: create schedule {name}",
            wrap_undo=True,
        )

    return tools
