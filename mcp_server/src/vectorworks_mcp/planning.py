"""Project planning: an Excel task tracker linked to Vectorworks drawings.

The tracker (an .xlsx kept by the team, e.g. 'Project Nova: Task Tracker') stays the master.
This module

* reads it: one row per asset (R.C.01 Reception Counter ...) with its design, freeze, model
  check, handover, drawing and review stages, batch and handover date;
* matches its asset codes against names in the open drawing (sheet layers and their titles,
  viewports, design layers, symbol definitions) and suggests a drawing progress;
* remembers per drawing file which tracker (and which groups or codes) belongs to it, in
  ~/.vectorworks-mcp/planning/links.json, so reopening the file brings its planning back;
* writes back only the drawing columns (Drawing Progress / Drawing Status), and only on request.
  Write-back edits just those cells inside the .xlsx package, so logos, comments, colours and
  dropdowns stay as they are, refuses while the file is open in Excel, refuses when a cell
  changed since it was read, and keeps a backup copy first.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

# Header text (lower case, stripped) -> field. Checked in order; first match wins per column.
HEADER_KEYS: list[tuple[str, str]] = [
    ("asset name", "name"),
    ("v2 design", "v2_design"),
    ("v3 design", "v3_design"),
    ("pre-drawing model check", "model_check"),
    ("model check", "model_check"),
    ("drawing handover", "handover_date"),
    ("handover to", "handover_to_drafter"),
    ("tech int", "tech_int"),
    ("drawing progress", "drawing_progress"),
    ("drawing status", "drawing_status"),
    ("review status", "review_status"),
    ("drawing batch", "batch"),
    ("batch", "batch"),
    ("freeze", "freeze"),
    ("notes", "notes"),
    ("responsible", "responsible"),
    ("group", "group"),
    ("code", "code"),
]
# The two columns the drawing side may write.
WRITABLE = ("drawing_progress", "drawing_status")
STAGE_VALUES = ("Start Needed", "In Progress", "Complete", "Not Needed")
DRAWING_STATUS_VALUES = ("Yet to start", "In review", "Amends needed", "Approved")
HOLD_WORDS = ("KILLED", "POST MIAMI", "ON HOLD", "CANCEL")

# An asset code in a name: at least two letter parts, then a number (R.C.01, IA-W-01,
# B.CM.01, M_BR_01), optionally a trailing variant (B.C.1.A).
CODE_IN_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z]{1,3}(?:[._-][A-Za-z]{1,3})+[._-]\d{1,3}(?:[._-][A-Za-z])?)(?![A-Za-z0-9])")

LINKS_DIR = Path.home() / ".vectorworks-mcp" / "planning"


# ---------------------------------------------------------------------------------------------
# Codes
# ---------------------------------------------------------------------------------------------

def code_key(code: Any) -> str | None:
    """A comparable key: 'R.C.01' / 'r.c.1' / 'W.L.01 (R)' / 'R-C-01' -> 'R.C.1'. None for
    empty or placeholder codes (TBC)."""
    if code is None:
        return None
    s = re.sub(r"\(.*?\)", "", str(code)).strip().upper()
    if not s or s in ("TBC", "TBD", "-", "N/A"):
        return None
    parts = [p for p in re.split(r"[._\-\s]+", s) if p]
    out = []
    for p in parts:
        out.append(str(int(p)) if p.isdigit() else p)
    return ".".join(out) or None


def codes_in_text(text: str) -> list[str]:
    """Asset code keys found in a layer, sheet or symbol name."""
    out = []
    for m in CODE_IN_TEXT_RE.finditer(text or ""):
        k = code_key(m.group(1))
        if k and k not in out:
            out.append(k)
    return out


# ---------------------------------------------------------------------------------------------
# Reading the tracker
# ---------------------------------------------------------------------------------------------

def _clean(v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
        return v or None
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _iso(v: Any) -> str | None:
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return None


def _header_map(row: tuple) -> dict[str, int] | None:
    """Field -> column index (1-based) when this row is a tracker header row."""
    cols: dict[str, int] = {}
    seen_resp = 0
    for cell in row:
        if not isinstance(cell.value, str):
            continue
        h = cell.value.strip().lower()
        for key, field in HEADER_KEYS:
            if key in h:
                if field == "responsible":
                    seen_resp += 1
                    field = "responsible" if seen_resp == 1 else "check_responsible"
                if field not in cols:
                    cols[field] = cell.column
                break
    if "code" in cols and "name" in cols:
        return cols
    return None


def _validations(ws: Any) -> dict[str, list[str]]:
    """Column letter -> allowed values, from the sheet's dropdown lists."""
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.cell_range import CellRange

    out: dict[str, list[str]] = {}
    for dv in ws.data_validations.dataValidation:
        if dv.type != "list" or not dv.formula1 or not dv.formula1.startswith('"'):
            continue
        values = [v.strip() for v in dv.formula1.strip('"').split(",")]
        for rng in str(dv.sqref).split():
            cr = CellRange(rng)
            for c in range(cr.min_col, cr.max_col + 1):
                out.setdefault(get_column_letter(c), values)
    return out


def read_tracker(path: str | Path, sheet: str | None = None) -> dict[str, Any]:
    """Read a task tracker. Returns {path, sheet, title, columns, allowed, assets, warnings}."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    p = Path(path).expanduser()
    if p.suffix.lower() != ".xlsx":
        raise ValueError("the tracker must be an .xlsx file")
    if not p.is_file():
        raise ValueError("tracker not found: %s" % p)
    wb = load_workbook(p, data_only=True)
    sheets = [wb[sheet]] if sheet else wb.worksheets
    if sheet and sheet not in wb.sheetnames:
        raise ValueError("no sheet '%s' in the tracker" % sheet)

    for ws in sheets:
        assets: list[dict[str, Any]] = []
        cols: dict[str, int] | None = None
        title = None
        section = None
        group_name = group_letter = None
        warnings: list[str] = []
        for row in ws.iter_rows():
            hm = _header_map(row)
            if hm:
                cols = hm
                group_name = group_letter = None
                continue
            vals = {c.column: _clean(c.value) for c in row if _clean(c.value) is not None}
            if not vals:
                continue
            if cols is None:
                # Above the first header: the title, then a section name.
                text = next((v for v in vals.values() if isinstance(v, str)), None)
                if text and title is None:
                    title = text
                elif text and len(vals) == 1 and text.isupper():
                    section = text
                continue
            name_col = cols["name"]
            if len(vals) == 1 and isinstance(next(iter(vals.values())), str) and next(iter(vals)) == name_col \
                    and str(vals[name_col]).isupper():
                section = vals[name_col]  # a new section title inside the sheet
                continue
            gcol = cols.get("group")
            if gcol:
                if gcol > 1 and vals.get(gcol - 1):
                    group_name = str(vals[gcol - 1])
                    group_letter = None
                if vals.get(gcol):
                    group_letter = str(vals[gcol])
            a: dict[str, Any] = {"row": row[0].row, "section": section,
                                 "group": group_name, "group_code": group_letter}
            for field, c in cols.items():
                if field == "group":
                    continue
                v = vals.get(c)
                if field == "handover_date":
                    a[field] = _iso(v) or (str(v) if v is not None else None)
                else:
                    a[field] = str(v) if isinstance(v, (int, float)) and field != "batch" else v
            if not a.get("code") and not a.get("name"):
                continue
            a["key"] = code_key(a.get("code"))
            a["kind"] = "group" if (a["key"] and group_letter and a["key"] == code_key(group_letter)) else "asset"
            assets.append(a)

        if cols is None:
            continue
        # Data problems worth knowing before matching.
        keys: dict[str, list[int]] = {}
        for a in assets:
            if a["key"]:
                keys.setdefault(a["key"], []).append(a["row"])
            if a["kind"] == "asset" and a["key"] and "." not in a["key"]:
                warnings.append("row %d: code '%s' looks incomplete (%s)" % (a["row"], a.get("code"), a.get("name")))
            if not a.get("name"):
                warnings.append("row %d: %s has no name" % (a["row"], a.get("code")))
            if a["kind"] == "asset" and a["key"] and not a.get("handover_date") and not _on_hold(a):
                warnings.append("row %d: %s has no handover date" % (a["row"], a.get("code")))
        for k, rows in keys.items():
            if len(rows) > 1:
                warnings.append("code %s is used on rows %s" % (k, ", ".join(map(str, rows))))
        letters = {f: get_column_letter(c) for f, c in cols.items()}
        allowed = _validations(ws)
        return {
            "path": str(p),
            "sheet": ws.title,
            "title": title,
            "columns": letters,
            "allowed": {f: allowed.get(letters[f]) for f in WRITABLE if f in letters},
            "assets": assets,
            "warnings": warnings,
            "modified": dt.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"),
        }
    raise ValueError("no tracker header row (with 'Code' and 'Asset name') found in %s" % p.name)


# ---------------------------------------------------------------------------------------------
# Status and matching
# ---------------------------------------------------------------------------------------------

def _yes(v: Any) -> bool:
    return str(v or "").strip().lower() in ("yes", "y", "true", "1", "complete")


def _on_hold(a: dict[str, Any]) -> bool:
    text = " ".join(str(a.get(f) or "") for f in ("freeze", "notes", "batch")).upper()
    return any(w in text for w in HOLD_WORDS)


def readiness(a: dict[str, Any]) -> tuple[str, list[str]]:
    """'on hold', 'blocked' (with reasons) or 'ready' to draw."""
    if _on_hold(a):
        return "on hold", [str(a.get("freeze") or a.get("notes") or "on hold")]
    why = []
    freeze = str(a.get("freeze") or "").strip()
    if freeze.upper() != "YES":
        why.append("freeze: %s" % (freeze or "not set"))
    mc = str(a.get("model_check") or "").strip()
    if mc not in ("Complete", "Not Needed"):
        why.append("model check: %s" % (mc or "not set"))
    if not _yes(a.get("handover_to_drafter")):
        why.append("not handed over")
    return ("ready", []) if not why else ("blocked", why)


def match_drawing(facts: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Code key -> what the drawing has for it: sheets, viewports, design layers, symbols."""
    found: dict[str, dict[str, Any]] = {}

    def hit(key: str) -> dict[str, Any]:
        return found.setdefault(key, {"sheets": [], "viewports": 0, "out_of_date": 0,
                                      "design_layers": [], "symbols": []})

    for sh in facts.get("sheets") or []:
        keys = codes_in_text(sh.get("name", "")) + codes_in_text(sh.get("title", ""))
        for vp in sh.get("vp") or []:
            keys += codes_in_text(vp.get("name", "")) + codes_in_text(vp.get("title", ""))
        for k in dict.fromkeys(keys):
            f = hit(k)
            f["sheets"].append(sh.get("name"))
            f["viewports"] += int(sh.get("viewports") or 0)
            f["out_of_date"] += int(sh.get("out_of_date") or 0)
    for name in facts.get("design_layers") or []:
        for k in codes_in_text(name):
            hit(k)["design_layers"].append(name)
    for name in facts.get("symbols") or []:
        for k in codes_in_text(name):
            hit(k)["symbols"].append(name)
    return found


def _lookup(found: dict[str, dict[str, Any]], key: str | None) -> dict[str, Any] | None:
    """The drawing entry for a tracker code; variants (B.C.1.A) count for their base (B.C.1)."""
    if not key or "." not in key:
        return None  # a bare group letter (R) is not matched against the drawing
    out = None
    for k, v in found.items():
        if k == key or k.startswith(key + "."):
            if out is None:
                out = {"sheets": [], "viewports": 0, "out_of_date": 0, "design_layers": [], "symbols": []}
            for f in ("sheets", "design_layers", "symbols"):
                out[f] += [x for x in v[f] if x not in out[f]]
            out["viewports"] += v["viewports"]
            out["out_of_date"] += v["out_of_date"]
    return out


def suggest_progress(a: dict[str, Any], d: dict[str, Any] | None) -> str | None:
    """A Drawing Progress the drawing supports, only when it is ahead of the tracker.
    Never 'Complete' (that stays a person's call) and never a step back."""
    current = str(a.get("drawing_progress") or "").strip()
    if not d or current in ("In Progress", "Complete", "Not Needed"):
        return None
    if d["sheets"] or d["design_layers"] or d["symbols"]:
        return "In Progress"
    return None


def in_scope(a: dict[str, Any], link: dict[str, Any] | None) -> bool:
    if not link:
        return True
    groups = {str(g).strip().upper() for g in link.get("groups") or [] if str(g).strip()}
    codes = {code_key(c) for c in link.get("codes") or []} - {None}
    if not groups and not codes:
        return True
    if a.get("key") in codes:
        return True
    g = {str(a.get("group_code") or "").upper(), str(a.get("group") or "").strip().upper()}
    return bool(groups & g)


def plan(tracker: dict[str, Any], facts: dict[str, Any] | None, link: dict[str, Any] | None = None,
         today: dt.date | None = None) -> dict[str, Any]:
    """Join the tracker with the drawing: one line per asset in scope, with readiness, what the
    drawing has, a suggested drawing progress and how many days are left to the handover date."""
    today = today or dt.date.today()
    found = match_drawing(facts or {})
    lines = []
    used: set[str] = set()
    for a in tracker["assets"]:
        if not in_scope(a, link):
            continue
        state, why = readiness(a)
        d = _lookup(found, a.get("key")) if facts is not None else None
        if d:
            used.update(k for k in found if a["key"] and (k == a["key"] or k.startswith(a["key"] + ".")))
        days = None
        if a.get("handover_date") and re.match(r"\d{4}-\d{2}-\d{2}$", str(a["handover_date"])):
            days = (dt.date.fromisoformat(a["handover_date"]) - today).days
        line = {k: a.get(k) for k in ("row", "section", "group", "group_code", "code", "key", "kind", "name",
                                      "batch", "handover_date", "freeze", "model_check", "responsible",
                                      "check_responsible", "handover_to_drafter", "drawing_progress",
                                      "drawing_status", "review_status", "notes")}
        line.update({"state": state, "blocked_by": why, "drawing": d, "days_left": days,
                     "suggest": suggest_progress(a, d) if facts is not None else None})
        if facts is not None and not d and a["kind"] == "asset" and a.get("key") \
                and str(a.get("drawing_progress") or "") == "Complete":
            line["flag"] = "Complete in the tracker, not found in this drawing"
        lines.append(line)
    unknown = sorted(k for k in found if k not in used)
    batches: dict[str, dict[str, int]] = {}
    for ln in lines:
        b = batches.setdefault(str(ln.get("batch") or "Unassigned"), {"assets": 0, "ready": 0, "complete": 0})
        b["assets"] += 1
        b["ready"] += ln["state"] == "ready"
        b["complete"] += str(ln.get("drawing_progress") or "") == "Complete"
    return {
        "tracker": {k: tracker.get(k) for k in ("path", "sheet", "title", "modified", "columns", "allowed")},
        "lines": lines,
        "batches": batches,
        "suggestions": sum(1 for ln in lines if ln.get("suggest")),
        "in_drawing_not_in_tracker": [{"key": k, **found[k]} for k in unknown],
        "warnings": tracker.get("warnings", []),
        "doc": (facts or {}).get("doc"),
    }


# ---------------------------------------------------------------------------------------------
# Links: which tracker belongs to which drawing file
# ---------------------------------------------------------------------------------------------

def _links_file(base: Path | None = None) -> Path:
    return (base or LINKS_DIR) / "links.json"


def doc_key(doc: dict[str, Any] | None) -> str | None:
    if not doc:
        return None
    return doc.get("file_path") or doc.get("file") or None


def load_links(base: Path | None = None) -> dict[str, Any]:
    f = _links_file(base)
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def get_link(doc: dict[str, Any] | None, base: Path | None = None) -> dict[str, Any] | None:
    links = load_links(base)
    key = doc_key(doc)
    if key in links:
        return links[key]
    name = (doc or {}).get("file")
    # The file was moved or opened from another place: fall back to the same file name.
    for k, v in links.items():
        if name and Path(k).name == name:
            return {**v, "matched_by_name": k}
    return None


def set_link(doc: dict[str, Any], tracker: str, sheet: str | None = None, groups: list[str] | None = None,
             codes: list[str] | None = None, base: Path | None = None) -> dict[str, Any]:
    key = doc_key(doc)
    if not key:
        raise ValueError("the drawing has no file name yet: save it first")
    t = Path(tracker).expanduser()
    read_tracker(t, sheet)  # must be readable
    links = load_links(base)
    links[key] = {"tracker": str(t), "sheet": sheet, "groups": groups or [], "codes": codes or [],
                  "updated": dt.datetime.now().isoformat(timespec="seconds")}
    f = _links_file(base)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(links, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)
    return links[key]


def remove_link(doc: dict[str, Any], base: Path | None = None) -> bool:
    links = load_links(base)
    key = doc_key(doc)
    if key not in links:
        return False
    del links[key]
    _links_file(base).write_text(json.dumps(links, indent=2, ensure_ascii=False), encoding="utf-8")
    return True


# ---------------------------------------------------------------------------------------------
# Write-back: change single cells inside the .xlsx package
# ---------------------------------------------------------------------------------------------

def lock_file(path: Path) -> Path | None:
    """Excel's '~$name.xlsx' owner file while the workbook is open."""
    for cand in (path.with_name("~$" + path.name), path.with_name("~$" + path.name[2:])):
        if cand.exists():
            return cand
    return None


def _sheet_part(z: zipfile.ZipFile, sheet: str) -> str:
    wb = z.read("xl/workbook.xml").decode("utf-8")
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    m = None
    for s in re.finditer(r"<sheet\b[^>]*>", wb):
        tag = s.group(0)
        nm = re.search(r'\bname="([^"]*)"', tag)
        if nm and _xml_unescape(nm.group(1)) == sheet:
            m = re.search(r'\br:id="([^"]*)"', tag)
            break
    if not m:
        raise ValueError("sheet '%s' not found in the workbook" % sheet)
    rid = m.group(1)
    for r in re.finditer(r"<Relationship\b[^>]*>", rels):
        tag = r.group(0)
        if re.search(r'\bId="%s"' % re.escape(rid), tag):
            target = re.search(r'\bTarget="([^"]*)"', tag).group(1)
            return target.lstrip("/") if target.startswith("/") else "xl/" + target
    raise ValueError("sheet part for '%s' not found" % sheet)


def _xml_unescape(s: str) -> str:
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def _col_num(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n


def _set_cell(xml: str, ref: str, value: str) -> str:
    """Replace (or insert) one cell as an inline string, keeping its style."""
    col, row = re.match(r"([A-Z]+)(\d+)$", ref).groups()
    new_inner = '<is><t xml:space="preserve">%s</t></is>' % escape(value)
    cell_re = re.compile(r'<c r="%s"(?P<attrs>[^>]*?)(?:/>|>(?P<body>.*?)</c>)' % ref, re.S)
    m = cell_re.search(xml)
    if m:
        attrs = re.sub(r'\s+t="[^"]*"', "", m.group("attrs"))
        return xml[:m.start()] + '<c r="%s"%s t="inlineStr">%s</c>' % (ref, attrs, new_inner) + xml[m.end():]
    row_re = re.compile(r'<row r="%s"(?P<attrs>[^>]*?)(?:/>|>(?P<body>.*?)</row>)' % row, re.S)
    rm = row_re.search(xml)
    cell = '<c r="%s" t="inlineStr">%s</c>' % (ref, new_inner)
    if not rm:
        raise ValueError("row %s not found in the sheet" % row)
    body = rm.group("body") or ""
    # Insert before the first cell that comes after this column.
    pos = len(body)
    for cm in re.finditer(r'<c r="([A-Z]+)%s"' % row, body):
        if _col_num(cm.group(1)) > _col_num(col):
            pos = cm.start()
            break
    body = body[:pos] + cell + body[pos:]
    return xml[:rm.start()] + '<row r="%s"%s>%s</row>' % (row, rm.group("attrs"), body) + xml[rm.end():]


def write_back(tracker_path: str | Path, sheet: str, updates: list[dict[str, Any]],
               backup_dir: Path | None = None) -> dict[str, Any]:
    """Write drawing columns back to the tracker. updates: [{row, field, value, expect}] where
    field is drawing_progress or drawing_status and `expect` is the value the panel showed
    (the write is refused when the cell changed since). Returns {written, backup}."""
    p = Path(tracker_path).expanduser()
    if not updates:
        return {"written": [], "backup": None}
    lk = lock_file(p)
    if lk:
        raise PermissionError("the tracker is open in Excel (%s): close it and try again" % lk.name)
    current = read_tracker(p, sheet)
    by_row = {a["row"]: a for a in current["assets"]}
    cols = current["columns"]
    allowed = current.get("allowed") or {}
    refs: list[tuple[str, str, dict[str, Any]]] = []
    for u in updates:
        field = u.get("field")
        if field not in WRITABLE or field not in cols:
            raise ValueError("only %s can be written" % " and ".join(WRITABLE))
        a = by_row.get(int(u.get("row") or 0))
        if not a:
            raise ValueError("row %s is not an asset row of the tracker" % u.get("row"))
        value = str(u.get("value") or "").strip()
        values = allowed.get(field) or (STAGE_VALUES if field == "drawing_progress" else DRAWING_STATUS_VALUES)
        if value not in values:
            raise ValueError("'%s' is not one of %s" % (value, ", ".join(values)))
        if "expect" in u and (a.get(field) or None) != (u.get("expect") or None):
            raise ValueError("row %d (%s) changed in the tracker since it was read: now '%s'. Reload first."
                             % (a["row"], a.get("code"), a.get(field)))
        refs.append(("%s%d" % (cols[field], a["row"]), value, {"row": a["row"], "code": a.get("code"),
                                                               "field": field, "from": a.get(field), "to": value}))

    bdir = backup_dir or (LINKS_DIR / "backups")
    bdir.mkdir(parents=True, exist_ok=True)
    backup = bdir / ("%s %s%s" % (p.stem, dt.datetime.now().strftime("%Y%m%d-%H%M%S"), p.suffix))
    shutil.copy2(p, backup)

    with zipfile.ZipFile(p) as z:
        part = _sheet_part(z, sheet)
        xml = z.read(part).decode("utf-8")
        for ref, value, _ in refs:
            xml = _set_cell(xml, ref, value)
        fd, tmp = tempfile.mkstemp(suffix=".xlsx", dir=str(p.parent))
        os.close(fd)
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
                for info in z.infolist():
                    data = xml.encode("utf-8") if info.filename == part else z.read(info.filename)
                    out.writestr(info, data)
        except Exception:
            os.unlink(tmp)
            raise
    # Check the result reads back before replacing the original.
    try:
        check = read_tracker(tmp, sheet)
        rows = {a["row"]: a for a in check["assets"]}
        for _, value, w in refs:
            if (rows.get(w["row"]) or {}).get(w["field"]) != value:
                raise ValueError("write check failed on row %d" % w["row"])
    except Exception:
        os.unlink(tmp)
        raise
    os.replace(tmp, p)
    return {"written": [w for _, _, w in refs], "backup": str(backup)}
