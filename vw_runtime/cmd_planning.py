"""Project planning facts (1 read-only command).

`planning_facts` returns what the planning page needs to see in the open drawing: the file
path, the sheet layers (title, viewports and whether any viewport is out of date), the design
layers and the symbol definitions. Matching these names against the asset codes of a project
tracker (R.C.01, B.B.02 ...) happens in the MCP server (vectorworks_mcp/planning.py).
Nothing in the drawing is changed.

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import time

import vs

try:
    from .vw_utils import CTX, T_VIEWPORT, _all_layers, _type, command
except ImportError:  # executed as a top-level module inside Vectorworks
    from vw_utils import CTX, T_VIEWPORT, _all_layers, _type, command

SHEET_TITLE_VAR = 183  # sheet layer title
VP_DIRTY_VAR = 1004  # ovViewportDirty: the viewport is out of date
VP_DRAWING_TITLE_VAR = 1032  # viewport drawing title


def _str_var(h, sel):
    try:
        return str(vs.GetObjectVariableString(h, sel) or "").strip()
    except Exception:
        return ""


def _vp_dirty(vp):
    try:
        return bool(vs.GetObjectVariableBoolean(vp, VP_DIRTY_VAR))
    except Exception:
        return None


@command("planning_facts", mutating=False)
def cmd_planning_facts(p):
    """Sheet layers (title, viewports, out of date), design layers and symbol definitions of the
    open drawing, for matching against a project tracker. p: symbols (default True)."""
    t0 = time.time()
    doc = {}
    for key, fn in (("file", "GetFName"), ("file_path", "GetFPathName")):
        try:
            doc[key] = getattr(vs, fn)() or None
        except Exception:
            doc[key] = None

    sheets, design = [], []
    for lh in _all_layers():
        name = vs.GetLName(lh) or ""
        try:
            is_sheet = int(vs.GetObjectVariableInt(lh, 154)) == 2
        except Exception:
            is_sheet = False
        if not is_sheet:
            design.append(name)
            continue
        vps = []
        h = vs.FInLayer(lh)
        while h:
            try:
                if _type(h) == T_VIEWPORT:
                    vps.append({"name": vs.GetName(h) or "", "title": _str_var(h, VP_DRAWING_TITLE_VAR),
                                "out_of_date": _vp_dirty(h)})
            except Exception:
                pass
            h = vs.NextObj(h)
        sheets.append({
            "name": name,
            "title": _str_var(lh, SHEET_TITLE_VAR),
            "viewports": len(vps),
            "out_of_date": sum(1 for v in vps if v["out_of_date"]),
            "vp": vps,
        })

    symbols = []
    if p.get("symbols", True) is not False:
        try:
            symbols = list(CTX.symbol_names())
        except Exception:
            symbols = []
    return {
        "doc": doc,
        "sheets": sheets,
        "design_layers": design,
        "symbols": symbols,
        "elapsed_s": round(time.time() - t0, 3),
    }
