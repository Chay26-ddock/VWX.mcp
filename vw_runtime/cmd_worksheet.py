"""Worksheet and schedule commands (5 commands: 2 read-only, 3 mutating).

Worksheets are document resources (object type 18). Rows and columns are 1-based;
column 0 of a row holds a database row's criteria (=DATABASE(...)). Numbers are
returned both as Vectorworks' display text (which follows the user's locale, e.g.
"0,33") and as a float `value`, so callers never have to parse localized strings.

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import vs

try:
    from .vw_utils import command
except ImportError:  # executed as a top-level module inside Vectorworks
    from vw_utils import command

T_WORKSHEET = 18
MAX_DIM = 500          # rows/columns accepted when creating a worksheet
MAX_CELLS_PER_CALL = 2000


# --------------------------------------------------------------------------- helpers


def _worksheet_names():
    lid, count = vs.BuildResourceList(T_WORKSHEET, 0, "")
    return [vs.GetNameFromResourceList(lid, i) for i in range(1, int(count) + 1)]


def _get_ws(name):
    if not name or not isinstance(name, str):
        raise ValueError("worksheet 'name' (string) is required")
    h = vs.GetObject(name)
    if not h or vs.GetTypeN(h) != T_WORKSHEET:
        raise ValueError("no worksheet named '%s' (use vw_list_worksheets)" % name)
    return h


def _dims(ws):
    rows, cols = vs.GetWSRowColumnCount(ws)
    return int(rows), int(cols)


def _cell(ws, row, col, include_formulas):
    out = {"col": col, "text": vs.GetWSCellString(ws, row, col)}
    try:
        if vs.IsWSCellNumber(ws, row, col):
            out["value"] = float(vs.GetWSCellValue(ws, row, col))
    except Exception:
        pass
    if include_formulas:
        formula = vs.GetWSCellFormula(ws, row, col)
        if formula and formula != out["text"]:
            out["formula"] = formula
    return out


def _subrow_cell(ws, row, col, sub):
    out = {"col": col, "text": vs.GetWSSubrowCellString(ws, row, col, sub)}
    try:
        if vs.IsWSSubrowCellNumber(ws, row, col, sub):
            out["value"] = float(vs.GetWSSubrowCellValue(ws, row, col, sub))
    except Exception:
        pass
    return out


def _write_cells(ws, cells):
    """Write [{row, col, value}] into ws. Strings starting with '=' are formulas."""
    if not isinstance(cells, list):
        raise ValueError("'cells' must be a list of {row, col, value}")
    if len(cells) > MAX_CELLS_PER_CALL:
        raise ValueError("at most %d cells per call" % MAX_CELLS_PER_CALL)
    rows, cols = _dims(ws)
    written = 0
    for i, cell in enumerate(cells):
        try:
            r = int(cell["row"])
            c = int(cell["col"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("cells[%d] needs integer 'row' and 'col'" % i)
        # column 0 is allowed: it holds a database row's criteria
        if not (1 <= r <= rows and 0 <= c <= cols):
            raise ValueError(
                "cells[%d] (row %d, col %d) is outside the worksheet (%d rows x %d cols)" % (i, r, c, rows, cols)
            )
        value = cell.get("value", "")
        if value is None:
            vs.ClearWSCell(ws, r, c, r, c)
        else:
            if isinstance(value, bool):
                value = "TRUE" if value else "FALSE"
            vs.SetWSCellFormulaN(ws, r, c, r, c, str(value))
        written += 1
    return written


def _place(ws, place_at):
    if place_at is None:
        return None
    try:
        x, y = float(place_at[0]), float(place_at[1])
    except (TypeError, ValueError, IndexError):
        raise ValueError("place_at must be [x, y] in document units")
    img = vs.CreateWSImage(ws, (x, y))
    if not img:
        raise ValueError("Vectorworks could not place the worksheet on the active layer")
    return [x, y]


def _new_ws(name, rows, cols):
    if not name or not isinstance(name, str):
        raise ValueError("worksheet 'name' (string) is required")
    if vs.GetObject(name):
        raise ValueError("an object or resource named '%s' already exists; pick another name" % name)
    rows, cols = int(rows), int(cols)
    if not (1 <= rows <= MAX_DIM and 1 <= cols <= MAX_DIM):
        raise ValueError("rows and cols must be between 1 and %d" % MAX_DIM)
    ws = vs.CreateWS(name, rows, cols)
    if not ws:
        raise ValueError("Vectorworks could not create worksheet '%s'" % name)
    return ws


# --------------------------------------------------------------------------- commands


@command("list_worksheets", mutating=False)
def cmd_list_worksheets(p):
    """List every worksheet in the document with its size and whether it is placed on a drawing."""
    out = []
    for name in _worksheet_names():
        ws = vs.GetObject(name)
        if not ws:
            continue
        rows, cols = _dims(ws)
        db_rows = []
        for r in range(1, rows + 1):
            try:
                if vs.IsWSDatabaseRow(ws, r):
                    db_rows.append(r)
            except Exception:
                pass
        placed = False
        try:
            placed = bool(vs.GetWSImage(ws))
        except Exception:
            pass
        out.append({"name": name, "rows": rows, "cols": cols, "database_rows": db_rows, "placed": placed})
    return {"count": len(out), "worksheets": out}


@command("read_worksheet", mutating=False)
def cmd_read_worksheet(p):
    """Read a worksheet as a table, expanding database rows into their sub-rows (one per object)."""
    ws = _get_ws(p.get("name"))
    if p.get("recalculate", True):
        vs.RecalculateWS(ws)
    rows, cols = _dims(ws)
    max_rows = int(p.get("max_rows", 200))
    max_subrows = int(p.get("max_subrows", 500))
    include_formulas = bool(p.get("include_formulas", True))
    include_empty = bool(p.get("include_empty", False))

    out_rows = []
    truncated = False
    for r in range(1, min(rows, max_rows) + 1):
        row = {"row": r}
        is_db = False
        try:
            is_db = bool(vs.IsWSDatabaseRow(ws, r))
        except Exception:
            pass
        cells = [_cell(ws, r, c, include_formulas) for c in range(1, cols + 1)]
        if is_db:
            row["database"] = True
            criteria = vs.GetWSCellFormula(ws, r, 0)
            if criteria:
                row["criteria"] = criteria
            row["column_formulas"] = [
                {"col": c, "formula": vs.GetWSCellFormula(ws, r, c)} for c in range(1, cols + 1)
            ]
            n = int(vs.GetWSSubrowCount(ws, r))
            row["subrow_count"] = n
            row["subrows"] = [
                [_subrow_cell(ws, r, c, s) for c in range(1, cols + 1)] for s in range(1, min(n, max_subrows) + 1)
            ]
            if n > max_subrows:
                truncated = True
        else:
            if not include_empty and not any(c["text"] or c.get("formula") for c in cells):
                continue
            row["cells"] = cells
        out_rows.append(row)
    if rows > max_rows:
        truncated = True
    return {"name": p["name"], "rows": rows, "cols": cols, "truncated": truncated, "table": out_rows}


@command("create_worksheet")
def cmd_create_worksheet(p):
    """Create a worksheet, fill cells (strings starting with '=' are formulas) and optionally place it."""
    ws = _new_ws(p.get("name"), p.get("rows", 10), p.get("cols", 5))
    written = _write_cells(ws, p.get("cells") or [])
    vs.RecalculateWS(ws)
    placed_at = _place(ws, p.get("place_at"))
    rows, cols = _dims(ws)
    return {"name": p["name"], "rows": rows, "cols": cols, "cells_written": written, "placed_at": placed_at}


@command("set_worksheet_cells")
def cmd_set_worksheet_cells(p):
    """Write cells in an existing worksheet. value=None clears a cell. add_rows grows it first."""
    ws = _get_ws(p.get("name"))
    add_rows = int(p.get("add_rows", 0) or 0)
    if add_rows < 0 or add_rows > MAX_DIM:
        raise ValueError("add_rows must be between 0 and %d" % MAX_DIM)
    if add_rows:
        rows, _ = _dims(ws)
        vs.InsertWSRows(ws, rows + 1, add_rows)
    written = _write_cells(ws, p.get("cells") or [])
    vs.RecalculateWS(ws)
    rows, cols = _dims(ws)
    return {"name": p["name"], "rows": rows, "cols": cols, "cells_written": written}


@command("create_schedule")
def cmd_create_schedule(p):
    """Create a schedule: a header row plus one database row listing every object matching `criteria`.

    criteria: Vectorworks criteria, e.g. "(PON='Door')", "(T=SYMBOL)", "(R IN ['Furniture'])".
    columns: [{"header": "Width", "formula": "=('Door'.'Width')"}, ...] - one per column.
    """
    criteria = p.get("criteria")
    if not criteria or not isinstance(criteria, str):
        raise ValueError("'criteria' is required, e.g. \"(PON='Door')\" or \"(T=SYMBOL)\"")
    columns = p.get("columns") or []
    if not isinstance(columns, list) or not columns:
        raise ValueError("'columns' must be a non-empty list of {header, formula}")
    title = p.get("title")
    header_row = 2 if title else 1
    db_row = header_row + 1
    ws = _new_ws(p.get("name"), db_row, len(columns))
    cells = []
    if title:
        cells.append({"row": 1, "col": 1, "value": str(title)})
    cells.append({"row": db_row, "col": 0, "value": "=DATABASE(%s)" % criteria})
    for i, col in enumerate(columns, start=1):
        if not isinstance(col, dict) or not col.get("formula"):
            raise ValueError("columns[%d] needs a 'formula', e.g. '=N' or \"=('Door'.'Width')\"" % (i - 1))
        formula = str(col["formula"])
        if not formula.startswith("="):
            formula = "=" + formula
        cells.append({"row": header_row, "col": i, "value": str(col.get("header", ""))})
        cells.append({"row": db_row, "col": i, "value": formula})
    _write_cells(ws, cells)
    vs.RecalculateWS(ws)
    if not vs.IsWSDatabaseRow(ws, db_row):
        raise ValueError("Vectorworks did not accept the criteria %r as a database row" % criteria)
    count = int(vs.GetWSSubrowCount(ws, db_row))
    placed_at = _place(ws, p.get("place_at"))
    return {
        "name": p["name"],
        "criteria": criteria,
        "database_row": db_row,
        "objects_matched": count,
        "columns": len(columns),
        "placed_at": placed_at,
    }
