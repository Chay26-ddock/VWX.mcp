"""Drawing list parsing (CSV / optional Excel .xlsx) and sheet-setup helpers.

CSV parsing and CSV template generation rely strictly on the Python standard library.
Excel (.xlsx) support uses `openpyxl` as an optional dependency and raises
`MissingExcelDependencyError` with a clear `pip install openpyxl` instruction if absent.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from pathlib import Path
from typing import Any

TEMPLATE_COLUMNS: list[str] = [
    "Drawing Code",
    "Drawing Name",
    "Page Size",
    "Orientation",
    "Scale",
    "DPI",
]

TEMPLATE_EXAMPLE_ROWS: list[list[Any]] = [
    ["A-101", "Ground Floor Plan", "A1", "Landscape", "1:50", 300],
    ["A-102", "Reflected Ceiling Plan", "A1", "Landscape", "1:50", 300],
    ["A-201", "Interior Elevations", "A2", "Landscape", "1:20", 300],
    ["A-301", "Millwork Details", "A3", "Portrait", "1:10", 300],
]

# Landscape (width, height) in mm
STANDARD_PAGE_SIZES_MM: dict[str, tuple[float, float]] = {
    "A0": (1189.0, 841.0),
    "A1": (841.0, 594.0),
    "A2": (594.0, 420.0),
    "A3": (420.0, 297.0),
    "A4": (297.0, 210.0),
    "ARCH C": (609.6, 457.2),
    "ARCH D": (914.4, 609.6),
    "ARCH E": (1219.2, 914.4),
}

# Case-insensitive English + Dutch header synonyms (normalized to lowercase ASCII words)
HEADER_SYNONYMS: dict[str, tuple[str, ...]] = {
    "code": (
        "drawing code",
        "drawing no",
        "drawing nr",
        "drawing number",
        "sheet code",
        "sheet no",
        "sheet nr",
        "sheet number",
        "tekeningnummer",
        "tekeningnr",
        "tekening nr",
        "tekening code",
        "tekeningcode",
        "bladnummer",
        "bladnr",
        "blad nr",
        "documentnummer",
        "document no",
        "document nr",
        "doc no",
        "doc nr",
        "dwg no",
        "dwg nr",
        "code",
        "nummer",
        "number",
        "nr",
        "no",
    ),
    "name": (
        "drawing name",
        "drawing title",
        "sheet name",
        "sheet title",
        "tekeningnaam",
        "tekeningtitel",
        "tekening naam",
        "bladtitel",
        "bladnaam",
        "omschrijving",
        "beschrijving",
        "description",
        "title",
        "titel",
        "name",
        "naam",
        "onderwerp",
    ),
    "size": (
        "page size",
        "sheet size",
        "paper size",
        "papierformaat",
        "bladformaat",
        "paginaformaat",
        "formaat",
        "format",
        "paper",
        "size",
        "afmeting",
    ),
    "orientation": (
        "orientation",
        "orientatie",
        "richting",
        "ligging",
    ),
    "scale": (
        "drawing scale",
        "tekenschaal",
        "scale",
        "schaal",
    ),
    "dpi": (
        "dpi",
        "resolution",
        "resolutie",
    ),
}

_SIZE_DIM_RE = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*[xX\u00d7\*]\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*$"
)
_SCALE_RATIO_RE = re.compile(r"1\s*[:/]\s*(\d+(?:[.,]\d+)?)")
_SCALE_NUM_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*$")


class MissingExcelDependencyError(RuntimeError):
    """Raised when .xlsx support is requested without openpyxl installed."""


def _import_openpyxl() -> Any:
    try:
        import openpyxl  # type: ignore[import-not-found]
    except ImportError as exc:
        raise MissingExcelDependencyError(
            "Excel (.xlsx) support requires openpyxl. Install it with: pip install openpyxl "
            "(or export your drawing list as .csv, which works without extra packages)."
        ) from exc
    return openpyxl


def _norm_header(val: Any) -> str:
    """Normalize a spreadsheet header cell for English/Dutch synonym matching."""
    text = str(val or "").strip()
    if not text:
        return ""
    # Strip diacritics (e.g. Oriëntatie -> orientatie)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return text


def _match_header_field(header_cell: Any) -> str | None:
    norm = _norm_header(header_cell)
    if not norm:
        return None
    # Pass 1: exact synonym match
    for field, synonyms in HEADER_SYNONYMS.items():
        if norm in synonyms:
            return field
    # Pass 2: multi-word substring match (avoid matching single short words like 'no' inside 'notes')
    for field, synonyms in HEADER_SYNONYMS.items():
        for syn in synonyms:
            if len(syn) >= 4 and re.search(r"\b" + re.escape(syn) + r"\b", norm):
                return field
    return None


def detect_header_row(rows: list[list[Any]], max_scan: int = 15) -> tuple[int, dict[str, int]]:
    """Find the most likely header row and return (row_index, {field: col_index})."""
    best_idx = -1
    best_map: dict[str, int] = {}
    best_score = 0

    for r_idx, row in enumerate(rows[:max_scan]):
        mapping: dict[str, int] = {}
        for c_idx, cell in enumerate(row):
            field = _match_header_field(cell)
            if field and field not in mapping:
                mapping[field] = c_idx
        score = len(mapping) * 10
        if "code" in mapping:
            score += 5
        if "name" in mapping:
            score += 4
        if score > best_score:
            best_score = score
            best_idx = r_idx
            best_map = mapping

    return best_idx, best_map


def parse_orientation(raw: Any, default: str = "landscape") -> str:
    """Parse landscape/portrait (English or Dutch)."""
    s = _norm_header(raw)
    if not s:
        return default
    if s in ("portrait", "staand", "p", "vert", "vertical", "verticaal"):
        return "portrait"
    if s in ("landscape", "liggend", "l", "horiz", "horizontal", "horizontaal"):
        return "landscape"
    return default


def parse_page_size(raw: Any, orientation: str | None = None) -> dict[str, Any]:
    """Parse ISO/ARCH format or custom WxH mm into {page_size, page_width_mm, page_height_mm, orientation}."""
    s = str(raw or "").strip()
    explicit_orient = parse_orientation(orientation, default="") if orientation else ""

    if not s:
        w, h = STANDARD_PAGE_SIZES_MM["A1"]
        eff = explicit_orient or "landscape"
        if eff == "portrait":
            w, h = h, w
        return {"page_size": "A1", "page_width_mm": w, "page_height_mm": h, "orientation": eff, "inferred": True}

    m_dim = _SIZE_DIM_RE.match(s)
    if m_dim:
        w = float(m_dim.group(1).replace(",", "."))
        h = float(m_dim.group(2).replace(",", "."))
        if w > 0 and h > 0:
            eff = explicit_orient or ("portrait" if h > w else "landscape")
            if eff == "portrait" and w > h:
                w, h = h, w
            elif eff == "landscape" and h > w:
                w, h = h, w
            label = "Custom"
            long_s, short_s = max(w, h), min(w, h)
            for std_name, (sw, sh) in STANDARD_PAGE_SIZES_MM.items():
                if abs(long_s - sw) <= 3.5 and abs(short_s - sh) <= 3.5:
                    label = std_name
                    break
            return {
                "page_size": label,
                "page_width_mm": round(w, 2),
                "page_height_mm": round(h, 2),
                "orientation": eff,
                "inferred": False,
            }

    low = s.lower()
    embedded_orient = ""
    if any(tok in low for tok in ("portrait", "staand")):
        embedded_orient = "portrait"
    elif any(tok in low for tok in ("landscape", "liggend")):
        embedded_orient = "landscape"

    cleaned = re.sub(r"\b(iso|din|us|landscape|portrait|liggend|staand|sheet|paper|format)\b", " ", low)
    cleaned = re.sub(r"[\s_\-]+", " ", cleaned).strip().upper()
    m_iso = re.match(r"^(A[0-4])\s*([LP])?$", cleaned)
    key = None
    if m_iso:
        key = m_iso.group(1)
        if not embedded_orient and m_iso.group(2) == "P":
            embedded_orient = "portrait"
        elif not embedded_orient and m_iso.group(2) == "L":
            embedded_orient = "landscape"
    elif cleaned in STANDARD_PAGE_SIZES_MM:
        key = cleaned

    if key:
        w, h = STANDARD_PAGE_SIZES_MM[key]
        eff = explicit_orient or embedded_orient or "landscape"
        if eff == "portrait":
            w, h = h, w
        return {
            "page_size": key,
            "page_width_mm": w,
            "page_height_mm": h,
            "orientation": eff,
            "inferred": False,
        }

    # Fallback: default A1 with warning flag
    w, h = STANDARD_PAGE_SIZES_MM["A1"]
    eff = explicit_orient or "landscape"
    if eff == "portrait":
        w, h = h, w
    return {
        "page_size": "A1",
        "page_width_mm": w,
        "page_height_mm": h,
        "orientation": eff,
        "inferred": True,
        "warning": f"Unrecognized page size '{s}'; defaulted to A1",
    }


def parse_scale(raw: Any) -> float | None:
    """Parse architectural scale ('1:50', '1/100', '50', '1:200 / 1:500') into denominator float or None."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        if val <= 0:
            return None
        # Excel sometimes stores 1:50 as 0.02 if formatted as ratio/fraction
        if 0 < val < 1:
            return round(1.0 / val, 2)
        return val
    s = str(raw).strip()
    if not s:
        return None
    low = s.lower()
    if low in ("nts", "n.t.s.", "nvt", "n.v.t.", "n/a", "-", "—", "none", "diverse", "varied", "various"):
        return None
    m = _SCALE_RATIO_RE.search(s)
    if m:
        val = float(m.group(1).replace(",", "."))
        return val if val > 0 else None
    m_num = _SCALE_NUM_RE.match(s)
    if m_num:
        val = float(m_num.group(1).replace(",", "."))
        if val <= 0:
            return None
        if 0 < val < 1:
            return round(1.0 / val, 2)
        return val
    return None


def parse_dpi(raw: Any, default: int = 300) -> int:
    """Parse sheet raster DPI into an integer in [36, 2400]."""
    if raw is None or str(raw).strip() == "":
        return default
    m = re.search(r"\d+", str(raw))
    if not m:
        return default
    val = int(m.group(0))
    return max(36, min(2400, val))


def _read_csv_rows(data: bytes) -> list[list[Any]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    sample = "\n".join(text.splitlines()[:10])
    delimiter = ","
    if sample.strip():
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            delimiter = dialect.delimiter
        except csv.Error:
            # Common European Excel CSV export uses semicolons
            if sample.count(";") > sample.count(","):
                delimiter = ";"
            elif sample.count("\t") > sample.count(","):
                delimiter = "\t"
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [list(row) for row in reader]


def _read_xlsx_rows(data: bytes) -> tuple[list[list[Any]], str]:
    openpyxl = _import_openpyxl()
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    try:
        ws = wb.active
        sheet_name = ws.title if ws is not None else ""
        rows: list[list[Any]] = []
        if ws is not None:
            for row in ws.iter_rows(values_only=True):
                rows.append(list(row))
        return rows, sheet_name
    finally:
        wb.close()


def parse_drawing_list_bytes(data: bytes, filename: str = "drawing_list.csv") -> dict[str, Any]:
    """Parse an uploaded CSV or Excel (.xlsx) drawing list into editable sheet rows.

    Auto-detects English & Dutch column headers; falls back gracefully when headers are
    missing so the user can still review/edit every row in the Control Panel preview table.
    """
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    sheet_name = ""
    if ext in (".xlsx", ".xlsm"):
        raw_rows, sheet_name = _read_xlsx_rows(data)
    elif ext in (".csv", ".tsv", ".txt", ""):
        raw_rows = _read_csv_rows(data)
    elif ext == ".xls":
        raise ValueError("Legacy .xls binary format is not supported. Save as .xlsx or .csv and upload again.")
    else:
        raise ValueError(f"Unsupported file type '{ext}'. Upload a .xlsx or .csv drawing list.")

    # Drop completely empty trailing/leading noise while preserving indices
    non_empty = [r for r in raw_rows if any(str(c or "").strip() for c in r)]
    if not non_empty:
        return {
            "rows": [],
            "detected_columns": {},
            "raw_headers": [],
            "header_row_index": -1,
            "sheet_name": sheet_name,
            "warnings": ["The uploaded file contained no data rows."],
        }

    header_idx, col_map = detect_header_row(non_empty)
    warnings: list[str] = []

    if header_idx >= 0 and col_map:
        raw_headers = [str(c or "").strip() for c in non_empty[header_idx]]
        data_rows = non_empty[header_idx + 1 :]
    else:
        # No header matched — assume standard order: Code | Name | Size | Scale
        raw_headers = []
        col_map = {"code": 0, "name": 1, "size": 2, "scale": 3}
        data_rows = non_empty
        warnings.append(
            "No recognized header row found; assumed column order Drawing No | Title | Size | Scale. "
            "Review the preview table below before creating sheets."
        )

    detected_labels: dict[str, str] = {}
    for field, c_idx in col_map.items():
        if 0 <= c_idx < len(raw_headers) and raw_headers[c_idx]:
            detected_labels[field] = raw_headers[c_idx]
        else:
            detected_labels[field] = f"Column {c_idx + 1}"

    if "code" not in col_map:
        warnings.append("Could not detect a Drawing Code / Sheet Number column — review and fill codes in the preview table.")

    parsed_rows: list[dict[str, Any]] = []

    def cell_at(row: list[Any], field: str) -> Any:
        idx = col_map.get(field)
        if idx is None or idx >= len(row):
            return None
        return row[idx]

    for row_num, row in enumerate(data_rows, start=1):
        code_raw = cell_at(row, "code")
        name_raw = cell_at(row, "name")
        size_raw = cell_at(row, "size")
        orient_raw = cell_at(row, "orientation")
        scale_raw = cell_at(row, "scale")
        dpi_raw = cell_at(row, "dpi")

        code = str(code_raw).strip() if code_raw is not None else ""
        name = str(name_raw).strip() if name_raw is not None else ""
        if not code and not name:
            continue

        size_info = parse_page_size(size_raw, orientation=str(orient_raw) if orient_raw is not None else None)
        if size_info.get("warning"):
            warnings.append(f"Row {row_num} ({code or name}): {size_info['warning']}")

        scale_val = parse_scale(scale_raw)
        dpi_val = parse_dpi(dpi_raw, default=300)

        parsed_rows.append(
            {
                "selected": True,
                "code": code,
                "name": name,
                "page_size": size_info["page_size"],
                "page_width_mm": size_info["page_width_mm"],
                "page_height_mm": size_info["page_height_mm"],
                "orientation": size_info["orientation"],
                "scale": scale_val,
                "dpi": dpi_val,
            }
        )

    return {
        "rows": parsed_rows,
        "detected_columns": detected_labels,
        "raw_headers": raw_headers,
        "header_row_index": header_idx,
        "sheet_name": sheet_name,
        "warnings": warnings,
    }


def build_template_csv() -> bytes:
    """Build the studio drawing-list CSV template with exact canonical headers."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(TEMPLATE_COLUMNS)
    for row in TEMPLATE_EXAMPLE_ROWS:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def build_template_xlsx() -> bytes:
    """Build the studio drawing-list Excel (.xlsx) template with exact canonical headers."""
    openpyxl = _import_openpyxl()
    from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-not-found]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Drawing List"

    ws.append(TEMPLATE_COLUMNS)
    header_fill = PatternFill(start_color="18181B", end_color="18181B", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    for col_idx in range(1, len(TEMPLATE_COLUMNS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for row in TEMPLATE_EXAMPLE_ROWS:
        ws.append(row)

    widths = [16, 30, 12, 14, 12, 10]
    for col_idx, width in enumerate(widths, start=1):
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = width
    ws.freeze_panes = "A2"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


REGISTER_COLUMNS: list[str] = [
    "Drawing Code",
    "Drawing Name",
    "Page Size",
    "Orientation",
    "Width (mm)",
    "Height (mm)",
    "DPI",
    "Viewports",
    "Title Block",
]


def _register_row_values(sheet: dict[str, Any]) -> list[Any]:
    code = str(sheet.get("name") or sheet.get("code") or "")
    title = str(sheet.get("sheet_title") or "")
    ps = str(sheet.get("page_size") or "")
    orient_raw = str(sheet.get("orientation") or "")
    orient = orient_raw.capitalize() if orient_raw else ""
    w_mm = sheet.get("page_width_mm")
    h_mm = sheet.get("page_height_mm")
    dpi = sheet.get("dpi")
    vp_cnt = sheet.get("viewport_count")
    tbb = str(sheet.get("title_block_style") or "").strip()
    if not tbb and sheet.get("has_title_block"):
        tbb = "Unstyled"
    return [
        code,
        title,
        ps,
        orient,
        round(float(w_mm), 1) if w_mm is not None else "",
        round(float(h_mm), 1) if h_mm is not None else "",
        int(dpi) if dpi is not None else "",
        int(vp_cnt) if vp_cnt is not None else "",
        tbb,
    ]


def build_register_csv(sheet_layers: list[dict[str, Any]]) -> bytes:
    """Export the active drawing's sheet layers as a CSV Drawing Register (stdlib-only)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(REGISTER_COLUMNS)
    for sh in sheet_layers:
        writer.writerow(_register_row_values(sh))
    return buf.getvalue().encode("utf-8")


def build_register_xlsx(sheet_layers: list[dict[str, Any]], doc_name: str = "") -> bytes:
    """Export the active drawing's sheet layers as a formatted Excel (.xlsx) Drawing Register."""
    openpyxl = _import_openpyxl()
    from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-not-found]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Drawing Register"

    ws.append(REGISTER_COLUMNS)
    header_fill = PatternFill(start_color="18181B", end_color="18181B", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    for col_idx in range(1, len(REGISTER_COLUMNS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for sh in sheet_layers:
        ws.append(_register_row_values(sh))

    widths = [16, 36, 12, 14, 13, 13, 9, 11, 24]
    for col_idx, width in enumerate(widths, start=1):
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = width
    ws.freeze_panes = "A2"

    if doc_name:
        wb.properties.title = f"Drawing Register — {doc_name}"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def build_table_csv(columns: list[str], rows: list[list[Any]]) -> bytes:
    """Export an arbitrary schedule/worksheet table as UTF-8 CSV (stdlib-only)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    if columns:
        writer.writerow(columns)
    for r in rows:
        writer.writerow(["" if v is None else v for v in r])
    return buf.getvalue().encode("utf-8")


def build_table_xlsx(columns: list[str], rows: list[list[Any]], title: str = "Schedule") -> bytes:
    """Export an arbitrary schedule/worksheet table as a formatted Excel (.xlsx) workbook."""
    openpyxl = _import_openpyxl()
    from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-not-found]

    wb = openpyxl.Workbook()
    ws = wb.active
    safe_title = re.sub(r"[\\/*?:\[\]]+", " ", str(title or "Schedule")).strip()[:31] or "Schedule"
    ws.title = safe_title

    header_fill = PatternFill(start_color="18181B", end_color="18181B", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

    col_count = len(columns) if columns else (max((len(r) for r in rows), default=0))
    if columns:
        ws.append(columns)
        for col_idx in range(1, len(columns) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")
        ws.freeze_panes = "A2"

    for r in rows:
        ws.append(["" if v is None else v for v in r])

    # Auto-size columns within sensible bounds
    for col_idx in range(1, col_count + 1):
        max_len = len(str(columns[col_idx - 1])) if columns and col_idx <= len(columns) else 8
        for r in rows[:200]:
            if col_idx <= len(r) and r[col_idx - 1] is not None:
                max_len = max(max_len, len(str(r[col_idx - 1])))
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = min(48, max(10, max_len + 3))

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


FFE_SCHEDULE_COLUMNS: list[str] = [
    "FF&E Code",
    "Category",
    "Name",
    "Description",
    "Placement Location",
    "Layer",
    "Class",
    "W (mm)",
    "D (mm)",
    "H (mm)",
    "Qty",
    "Manufacturer",
    "Model",
    "Finishes",
    "Supplier",
    "Unit Price",
    "Total Price",
    "Notes",
    "Phase",
    "SKU",
    "Finish Code",
    "Lead Time",
    "Tags",
    "Dimensions",
    "Snap",
]


def _ffe_row_values(item: dict[str, Any]) -> list[Any]:
    loc = item.get("placement_location") or item.get("rooms") or ""
    if isinstance(loc, list):
        loc = ", ".join(str(x) for x in loc if x)
    tags = item.get("tags") or ""
    if isinstance(tags, list):
        tags = ", ".join(str(x) for x in tags if x)
    dims = str(item.get("dimensions") or "").strip()
    if not dims:
        w = item.get("width_mm")
        d = item.get("depth_mm")
        h = item.get("height_mm")
        if w and d:
            dims = f"{int(w)}×{int(d)}" + (f"×{int(h)}" if h else "") + " mm"
    return [
        str(item.get("code") or ""),
        str(item.get("category") or ""),
        str(item.get("item_name") or item.get("name") or ""),
        str(item.get("description") or ""),
        str(loc),
        str(item.get("layer") or ""),
        str(item.get("class") or ""),
        int(item["width_mm"]) if item.get("width_mm") not in (None, "") else "",
        int(item["depth_mm"]) if item.get("depth_mm") not in (None, "") else "",
        int(item["height_mm"]) if item.get("height_mm") not in (None, "", 0) else "",
        int(item.get("qty") or 0),
        str(item.get("manufacturer") or ""),
        str(item.get("model") or ""),
        str(item.get("finish") or ""),
        str(item.get("supplier") or ""),
        float(item["unit_cost"]) if item.get("unit_cost") not in (None, "") else "",
        float(item["total_cost"]) if item.get("total_cost") not in (None, "") else "",
        str(item.get("notes") or ""),
        str(item.get("phase") or ""),
        str(item.get("sku") or ""),
        str(item.get("finish_code") or ""),
        str(item.get("lead_time") or ""),
        str(tags),
        dims,
        "",  # Snap image embedded directly in xlsx when snap_b64 is present
    ]


def build_ffe_csv(schedule_rows: list[dict[str, Any]]) -> bytes:
    """Export an FF&E schedule as UTF-8 CSV (stdlib-only)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(FFE_SCHEDULE_COLUMNS)
    for item in schedule_rows:
        writer.writerow(_ffe_row_values(item))
    return buf.getvalue().encode("utf-8")


_FFE_CATEGORY_SWATCHES: dict[str, tuple[str, str]] = {
    "furniture": ("EFE6DA", "7A4B1E"),
    "seating": ("EFE6DA", "7A4B1E"),
    "lighting": ("FEF3C7", "92400E"),
    "millwork": ("E4ECE7", "1F5137"),
    "joinery": ("E4ECE7", "1F5137"),
    "sanitary": ("E0F2FE", "075985"),
    "electrical": ("FCE7F3", "9D174D"),
    "rugs": ("EDE9FE", "5B21B6"),
    "soft": ("EDE9FE", "5B21B6"),
}


def _ffe_swatch_colors(category: str) -> tuple[str, str]:
    low = (category or "").lower()
    for kw, pair in _FFE_CATEGORY_SWATCHES.items():
        if kw in low:
            return pair
    return ("F4F4F5", "3F3F46")


def build_ffe_xlsx(
    ffe_data: dict[str, Any],
    doc_name: str = "",
    project_title: str = "",
    template: str = "studio_full",
) -> bytes:
    """Build a studio-grade 3-sheet FF&E Excel (.xlsx) workbook with selectable export templates:
      - 'studio_full': Full 22-column Studio Spec + By Category + By Room (default)
      - 'client_presentation': Clean client-facing Spec (Code, Category swatch, Item, Rooms, Dimensions, Finish, Qty, Notes)
      - 'procurement_qs': Tender / QS Procurement Spec (Code, Category, Item, SKU, Supplier, Phase, Lead Time, Qty, Unit Cost, Extended Cost)
    """
    from datetime import datetime

    openpyxl = _import_openpyxl()
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # type: ignore[import-not-found]

    tmpl = (template or "studio_full").strip().lower()
    if tmpl not in ("studio_full", "client_presentation", "procurement_qs"):
        tmpl = "studio_full"

    wb = openpyxl.Workbook()

    dark_fill = PatternFill(start_color="18181B", end_color="18181B", fill_type="solid")
    accent_fill = PatternFill(start_color="E85D44", end_color="E85D44", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8F7F4", end_color="F8F7F4", fill_type="solid")
    total_fill = PatternFill(start_color="EFECE6", end_color="EFECE6", fill_type="solid")
    thin_side = Side(border_style="thin", color="E4E4E0")
    border_cell = Border(bottom=thin_side)
    border_total = Border(top=Side(border_style="medium", color="18181B"), bottom=Side(border_style="double", color="18181B"))

    title_font = Font(name="Calibri", size=15, bold=True, color="18181B")
    sub_font = Font(name="Calibri", size=10, color="52525B")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=10, color="18181B")
    bold_font = Font(name="Calibri", size=10, bold=True, color="18181B")

    schedule = list(ffe_data.get("schedule") or [])
    by_category = list(ffe_data.get("by_category") or [])
    by_room = list(ffe_data.get("by_room") or [])
    total_instances = int(ffe_data.get("total_instances") or sum(int(r.get("qty") or 0) for r in schedule))
    unique_types = int(ffe_data.get("unique_types") or len(schedule))
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")

    # ---- Sheet 1: FF&E Schedule ----
    ws = wb.active
    ws.title = "FF&E Schedule"
    ws.views.sheetView[0].showGridLines = True

    tmpl_titles = {
        "studio_full": "FF&E Schedule",
        "client_presentation": "FF&E Client Presentation Schedule",
        "procurement_qs": "FF&E Procurement & QS Tender Schedule",
    }
    base_heading = tmpl_titles[tmpl]
    heading = project_title or (f"{base_heading} — {doc_name}" if doc_name else base_heading)
    ws["A1"] = heading
    ws["A1"].font = title_font
    ws.merge_cells("A1:K1")
    ws["A2"] = f"Generated {stamp}  ·  {unique_types} unique FF&E types  ·  {total_instances} total items  ·  Template: {tmpl.replace('_', ' ').title()}"
    ws["A2"].font = sub_font
    ws.merge_cells("A2:K2")
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 18
    ws.row_dimensions[3].height = 8

    hdr_row = 4
    first_data_row = hdr_row + 1

    if tmpl == "client_presentation":
        cols = ["Snap", "FF&E Code", "Category", "Name", "Tags", "Placement Location", "Dimensions (W×D×H mm)", "Finishes", "Qty", "Unit Price", "Notes"]
        widths = [16, 12, 20, 28, 16, 24, 22, 22, 8, 13, 24]
        right_cols = {9, 10}
        snap_col = 1
        cat_col = 3
        qty_col = 9
        unit_col = 10
        cost_col = None
    elif tmpl == "procurement_qs":
        cols = ["FF&E Code", "Category", "Name", "Tags", "SKU", "Supplier", "Manufacturer", "Phase", "Lead Time", "Status", "Qty", "Unit Cost", "Extended Cost", "Notes"]
        widths = [12, 20, 28, 14, 16, 20, 20, 14, 14, 14, 9, 13, 15, 24]
        right_cols = {11, 12, 13}
        snap_col = None
        cat_col = 2
        qty_col = 11
        unit_col = 12
        cost_col = 13
    else:
        cols = list(FFE_SCHEDULE_COLUMNS)
        widths = [12, 22, 28, 24, 24, 20, 26, 10, 10, 10, 8, 18, 16, 20, 16, 12, 13, 24, 13, 16, 14, 14, 16, 20, 16]
        right_cols = {8, 9, 10, 11, 16, 17}
        snap_col = 25
        cat_col = 2
        qty_col = 11
        unit_col = 16
        cost_col = 17

    for col_idx, col_name in enumerate(cols, start=1):
        c = ws.cell(row=hdr_row, column=col_idx, value=col_name)
        c.fill = dark_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="right" if col_idx in right_cols else "left", vertical="center")
    ws.row_dimensions[hdr_row].height = 22

    for i, item in enumerate(schedule):
        r_idx = first_data_row + i
        if tmpl == "client_presentation":
            dims_txt = str(item.get("dimensions") or "").strip()
            if not dims_txt:
                w_m = item.get("width_mm") or 0
                d_m = item.get("depth_mm") or 0
                h_m = item.get("height_mm") or 0
                dims_txt = f"{int(round(w_m))}×{int(round(d_m))}" + (f"×{int(round(h_m))}" if h_m else "") + " mm" if (w_m or d_m) else ""
            loc_val = item.get("placement_location") or item.get("rooms") or ""
            if isinstance(loc_val, list):
                loc_val = ", ".join(loc_val)
            tags_val = item.get("tags") or ""
            if isinstance(tags_val, list):
                tags_val = ", ".join(tags_val)
            uc = item.get("unit_cost")
            vals = [
                "",
                str(item.get("code") or ""),
                str(item.get("category") or ""),
                str(item.get("item_name") or item.get("name") or item.get("description") or ""),
                str(tags_val),
                str(loc_val),
                dims_txt,
                str(item.get("finish") or ""),
                int(item.get("qty") or 0),
                float(uc) if uc not in (None, "") else "",
                str(item.get("notes") or ""),
            ]
        elif tmpl == "procurement_qs":
            uc = item.get("unit_cost")
            tags_val = item.get("tags") or ""
            if isinstance(tags_val, list):
                tags_val = ", ".join(tags_val)
            vals = [
                str(item.get("code") or ""),
                str(item.get("category") or ""),
                str(item.get("item_name") or item.get("name") or item.get("description") or ""),
                str(tags_val),
                str(item.get("sku") or ""),
                str(item.get("supplier") or ""),
                str(item.get("manufacturer") or ""),
                str(item.get("phase") or ""),
                str(item.get("lead_time") or ""),
                str(item.get("status") or ""),
                int(item.get("qty") or 0),
                float(uc) if uc not in (None, "") else "",
                "",
                str(item.get("notes") or ""),
            ]
        else:
            vals = _ffe_row_values(item)

        cat_bg, cat_fg = _ffe_swatch_colors(str(item.get("category") or ""))
        cat_fill = PatternFill(start_color=cat_bg, end_color=cat_bg, fill_type="solid")
        cat_font = Font(name="Calibri", size=10, bold=True, color=cat_fg)

        for col_idx, val in enumerate(vals, start=1):
            c = ws.cell(row=r_idx, column=col_idx)
            if cost_col and col_idx == cost_col and unit_col and qty_col:
                u_let = openpyxl.utils.get_column_letter(unit_col)
                q_let = openpyxl.utils.get_column_letter(qty_col)
                c.value = f'=IF(ISNUMBER({u_let}{r_idx}), {q_let}{r_idx}*{u_let}{r_idx}, "")'
            else:
                c.value = val
            if col_idx == cat_col:
                c.fill = cat_fill
                c.font = cat_font
            else:
                c.font = bold_font if col_idx == (2 if snap_col == 1 else 1) else body_font
                if i % 2 == 1:
                    c.fill = zebra_fill
            c.border = border_cell
            if col_idx == qty_col or (tmpl == "studio_full" and col_idx in (8, 9, 10)):
                c.alignment = Alignment(horizontal="right", vertical="center")
                c.number_format = "#,##0"
            elif col_idx in (unit_col, cost_col):
                c.alignment = Alignment(horizontal="right", vertical="center")
                c.number_format = "#,##0.00"
            else:
                c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=(col_idx in (3, 4, len(cols))))

        # Optionally embed item thumbnail image into Snap column if base64 snap is present
        raw_snap = str(item.get("snap_b64") or "").strip()
        if snap_col and raw_snap:
            try:
                import base64
                from openpyxl.drawing.image import Image as XLImage  # type: ignore[import-not-found]
                b64_payload = raw_snap.split(",", 1)[1] if "," in raw_snap else raw_snap
                img_bytes = base64.b64decode(b64_payload)
                xl_img = XLImage(io.BytesIO(img_bytes))
                xl_img.width = 96
                xl_img.height = 68
                anchor_col = openpyxl.utils.get_column_letter(snap_col)
                ws.add_image(xl_img, f"{anchor_col}{r_idx}")
                ws.row_dimensions[r_idx].height = 56
            except Exception:
                pass

    last_data_row = first_data_row + len(schedule) - 1
    tot_row = max(first_data_row, last_data_row + 1)
    ws.cell(row=tot_row, column=1, value="TOTAL").font = bold_font
    ws.cell(row=tot_row, column=3, value=f"{unique_types} unique types").font = bold_font
    if schedule:
        q_let = openpyxl.utils.get_column_letter(qty_col)
        q_cell = ws.cell(row=tot_row, column=qty_col, value=f"=SUM({q_let}{first_data_row}:{q_let}{last_data_row})")
        q_cell.number_format = "#,##0"
        if cost_col:
            c_let = openpyxl.utils.get_column_letter(cost_col)
            t_cell = ws.cell(row=tot_row, column=cost_col, value=f"=SUM({c_let}{first_data_row}:{c_let}{last_data_row})")
            t_cell.number_format = "#,##0.00"
    for col_idx in range(1, len(cols) + 1):
        c = ws.cell(row=tot_row, column=col_idx)
        c.fill = total_fill
        c.font = bold_font
        c.border = border_total
        if col_idx in right_cols:
            c.alignment = Alignment(horizontal="right", vertical="center")
    ws.row_dimensions[tot_row].height = 22

    for col_idx, w in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = w
    ws.freeze_panes = f"A{first_data_row}"
    ws.auto_filter.ref = f"A{hdr_row}:{openpyxl.utils.get_column_letter(len(cols))}{max(hdr_row, last_data_row)}"

    # ---- Sheet 2: By Category ----
    ws_cat = wb.create_sheet("By Category")
    cat_cols = ["Category", "Unique Types", "Total Qty", "Estimated Cost"]
    for col_idx, col_name in enumerate(cat_cols, start=1):
        c = ws_cat.cell(row=1, column=col_idx, value=col_name)
        c.fill = accent_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="right" if col_idx > 1 else "left", vertical="center")
    ws_cat.row_dimensions[1].height = 22
    for i, ce in enumerate(by_category):
        r = 2 + i
        ws_cat.cell(row=r, column=1, value=str(ce.get("category") or "")).font = body_font
        c2 = ws_cat.cell(row=r, column=2, value=int(ce.get("unique_types") or 0))
        c3 = ws_cat.cell(row=r, column=3, value=int(ce.get("total_qty") or 0))
        c4 = ws_cat.cell(row=r, column=4, value=float(ce.get("total_cost") or 0.0))
        for cx, fmt in ((c2, "#,##0"), (c3, "#,##0"), (c4, "#,##0.00")):
            cx.font = body_font
            cx.alignment = Alignment(horizontal="right")
            cx.number_format = fmt
    if by_category:
        tr = 2 + len(by_category)
        ws_cat.cell(row=tr, column=1, value="TOTAL").font = bold_font
        ws_cat.cell(row=tr, column=2, value=f"=SUM(B2:B{tr - 1})").number_format = "#,##0"
        ws_cat.cell(row=tr, column=3, value=f"=SUM(C2:C{tr - 1})").number_format = "#,##0"
        ws_cat.cell(row=tr, column=4, value=f"=SUM(D2:D{tr - 1})").number_format = "#,##0.00"
        for col_idx in range(1, 5):
            c = ws_cat.cell(row=tr, column=col_idx)
            c.fill = total_fill
            c.font = bold_font
            c.border = border_total
    for col_idx, w in enumerate([28, 14, 14, 16], start=1):
        ws_cat.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = w
    ws_cat.freeze_panes = "A2"

    # ---- Sheet 3: By Room ----
    ws_rm = wb.create_sheet("By Room")
    rm_cols = ["Room / Space", "Layer", "FF&E Code", "Category", "Item / Symbol", "Dimensions (mm)", "Qty"]
    for col_idx, col_name in enumerate(rm_cols, start=1):
        c = ws_rm.cell(row=1, column=col_idx, value=col_name)
        c.fill = dark_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="right" if col_idx == 7 else "left", vertical="center")
    ws_rm.row_dimensions[1].height = 22
    for i, re_row in enumerate(by_room):
        r = 2 + i
        vals = [
            str(re_row.get("room") or ""),
            str(re_row.get("layer") or ""),
            str(re_row.get("code") or ""),
            str(re_row.get("category") or ""),
            str(re_row.get("item_name") or ""),
            str(re_row.get("dimensions") or ""),
            int(re_row.get("qty") or 0),
        ]
        for col_idx, val in enumerate(vals, start=1):
            c = ws_rm.cell(row=r, column=col_idx, value=val)
            c.font = body_font
            if i % 2 == 1:
                c.fill = zebra_fill
            if col_idx == 7:
                c.alignment = Alignment(horizontal="right")
                c.number_format = "#,##0"
    for col_idx, w in enumerate([26, 20, 12, 22, 28, 16, 8], start=1):
        ws_rm.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = w
    ws_rm.freeze_panes = "A2"

    wb.properties.title = heading
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def build_room_finish_csv(takeoff: dict[str, Any]) -> bytes:
    """Export Room Finish Material Rollup as UTF-8 CSV."""
    cols = ["Finish Type", "Finish Code", "Rooms Count", "Rooms", "Total Area (m2)", "Total Length (m)"]
    rows = [
        [
            r.get("finish_type") or "",
            r.get("finish_code") or "",
            int(r.get("rooms_count") or 0),
            r.get("rooms") or "",
            r.get("total_area_m2") or 0.0,
            r.get("total_length_m") or 0.0,
        ]
        for r in (takeoff.get("rollup") or [])
    ]
    return build_table_csv(cols, rows)


def build_room_finish_xlsx(takeoff: dict[str, Any], doc_name: str = "") -> bytes:
    """Build a 2-sheet Room & Finish Takeoff Excel workbook (Material Rollup + Room Finishes)."""
    openpyxl = _import_openpyxl()
    from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-not-found]

    wb = openpyxl.Workbook()
    dark_fill = PatternFill(start_color="18181B", end_color="18181B", fill_type="solid")
    accent_fill = PatternFill(start_color="E85D44", end_color="E85D44", fill_type="solid")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")

    ws1 = wb.active
    ws1.title = "Material Rollup"
    r_cols = ["Finish Type", "Finish Code", "Rooms Count", "Rooms", "Total Area (m²)", "Total Length (m)"]
    ws1.append(r_cols)
    for i in range(1, len(r_cols) + 1):
        c = ws1.cell(row=1, column=i)
        c.fill = accent_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="right" if i in (3, 5, 6) else "left", vertical="center")
    for r in (takeoff.get("rollup") or []):
        ws1.append([
            r.get("finish_type") or "",
            r.get("finish_code") or "",
            int(r.get("rooms_count") or 0),
            r.get("rooms") or "",
            float(r.get("total_area_m2") or 0.0),
            float(r.get("total_length_m") or 0.0),
        ])
    for i, w in enumerate([16, 26, 13, 36, 16, 16], start=1):
        ws1.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    ws1.freeze_panes = "A2"

    ws2 = wb.create_sheet("Room Finishes")
    rm_cols = ["No.", "Room Name", "Layer", "Area (m²)", "Perimeter (m)", "Ceiling H (m)", "Wall Area (m²)", "Floor Finish", "Baseboard", "Wall Finish", "Ceiling Finish", "Missing"]
    ws2.append(rm_cols)
    for i in range(1, len(rm_cols) + 1):
        c = ws2.cell(row=1, column=i)
        c.fill = dark_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="right" if i in (4, 5, 6, 7) else "left", vertical="center")
    for r in (takeoff.get("rooms") or []):
        ws2.append([
            r.get("number") or "",
            r.get("name") or "",
            r.get("layer") or "",
            float(r.get("area_m2") or 0.0),
            float(r.get("perimeter_m") or 0.0),
            float(r.get("ceiling_height_m") or 0.0),
            float(r.get("wall_area_m2") or 0.0),
            r.get("floor_finish") or "",
            r.get("baseboard_finish") or "",
            r.get("wall_finish") or "",
            r.get("ceiling_finish") or "",
            ", ".join(r.get("missing_finishes") or []),
        ])
    for i, w in enumerate([10, 22, 18, 12, 13, 13, 14, 18, 16, 20, 18, 16], start=1):
        ws2.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    ws2.freeze_panes = "A2"

    if doc_name:
        wb.properties.title = f"Room Finish Takeoff — {doc_name}"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


JOINERY_COLUMNS: list[str] = [
    "Code", "Kind", "Item / Unit", "Rooms", "Layer", "Class",
    "W (mm)", "D (mm)", "H (mm)", "Qty",
    "Door Finish", "Carcass Finish", "Countertop Finish", "Edge Banding", "Hardware", "Cutouts / Sinks", "Manufacturer", "Notes",
]


def _joinery_row(it: dict[str, Any]) -> list[Any]:
    return [
        it.get("code") or "", it.get("kind") or "", it.get("item_name") or "",
        it.get("rooms") or "", it.get("layer") or "", it.get("class") or "",
        int(it.get("width_mm") or 0), int(it.get("depth_mm") or 0), int(it.get("height_mm") or 0), int(it.get("qty") or 0),
        it.get("door_finish") or "", it.get("carcass_finish") or "", it.get("top_finish") or "",
        it.get("edge_banding") or "", it.get("hardware") or "", it.get("cutouts") or "",
        it.get("manufacturer") or "", it.get("notes") or "",
    ]


def build_joinery_csv(schedule: list[dict[str, Any]]) -> bytes:
    return build_table_csv(JOINERY_COLUMNS, [_joinery_row(it) for it in schedule])


def build_joinery_xlsx(schedule: list[dict[str, Any]], doc_name: str = "") -> bytes:
    return build_table_xlsx(JOINERY_COLUMNS, [_joinery_row(it) for it in schedule], title="Joinery Schedule")


_SYNC_META_COLS = {"vw_uuid", "uuid", "layer", "class", "object"}


def parse_sync_spreadsheet(data: bytes, filename: str) -> dict[str, Any]:
    """Parse an uploaded .xlsx or .csv keyed by VW_UUID for two-way record sync back to Vectorworks."""
    ext = Path(filename or "").suffix.lower()
    raw_rows: list[list[str]] = []
    if ext == ".csv":
        text = data.decode("utf-8-sig", errors="replace")
        raw_rows = [[str(c or "") for c in r] for r in csv.reader(io.StringIO(text))]
    elif ext in (".xlsx", ".xlsm"):
        openpyxl = _import_openpyxl()
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        try:
            ws = wb.active
            for row in ws.iter_rows(values_only=True):
                raw_rows.append(["" if v is None else str(v) for v in row])
        finally:
            wb.close()
    else:
        raise ValueError("Unsupported file type. Upload a .xlsx or .csv exported with a VW_UUID column.")

    # Locate header row containing VW_UUID (or UUID)
    hdr_idx = None
    uuid_col = None
    for idx, row in enumerate(raw_rows[:15]):
        norm = [c.strip().lower() for c in row]
        for ci, h in enumerate(norm):
            if h in ("vw_uuid", "uuid"):
                hdr_idx = idx
                uuid_col = ci
                break
        if hdr_idx is not None:
            break
    if hdr_idx is None or uuid_col is None:
        raise ValueError("Could not find a 'VW_UUID' column in the first 15 rows. Export the record table first so UUIDs stay linked.")

    headers = [c.strip() for c in raw_rows[hdr_idx]]
    record_fields = [h for h in headers if h and h.lower() not in _SYNC_META_COLS]
    parsed: list[dict[str, Any]] = []
    skipped = 0
    for row in raw_rows[hdr_idx + 1 :]:
        uid = row[uuid_col].strip() if uuid_col < len(row) else ""
        if not uid:
            skipped += 1
            continue
        fields: dict[str, str] = {}
        for ci, h in enumerate(headers):
            if not h or h.lower() in _SYNC_META_COLS:
                continue
            fields[h] = row[ci] if ci < len(row) else ""
        parsed.append({"uuid": uid, "fields": fields})

    return {
        "columns": headers,
        "record_fields": record_fields,
        "rows": parsed,
        "row_count": len(parsed),
        "skipped": skipped,
    }


BOQ_COLUMNS = [
    "Section",
    "Code",
    "Description",
    "Unit",
    "Net Qty",
    "Waste %",
    "Billable Qty",
    "Unit Rate",
    "Line Total",
    "Source",
]


def _boq_row_values(it: dict[str, Any]) -> list[Any]:
    qty = float(it.get("qty") or 0.0)
    waste = float(it.get("waste_pct") or 0.0)
    bill_q = round(qty * (1.0 + waste / 100.0), 2)
    ur = it.get("unit_rate")
    ur_f = float(ur) if ur not in (None, "") else None
    lt = round(bill_q * ur_f, 2) if ur_f is not None else ""
    return [
        it.get("section") or "05 Custom",
        it.get("code") or "",
        it.get("description") or "",
        it.get("unit") or "pcs",
        qty,
        waste,
        bill_q,
        ur_f if ur_f is not None else "",
        lt,
        it.get("source") or "",
    ]


def build_boq_csv(boq_data: dict[str, Any]) -> bytes:
    """Export the Bill of Quantities as UTF-8 CSV (works without openpyxl)."""
    items = boq_data.get("items") or []
    rows = [_boq_row_values(it) for it in items]
    return build_table_csv(BOQ_COLUMNS, rows)


def build_boq_xlsx(
    boq_data: dict[str, Any],
    doc_name: str = "",
    currency: str = "€",
    contingency_pct: float = 10.0,
    overhead_pct: float = 0.0,
    vat_pct: float = 21.0,
) -> bytes:
    """Export a 2-sheet QS Bill of Quantities Excel workbook with live formulas."""
    openpyxl = _import_openpyxl()
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws_sum = wb.active
    ws_sum.title = "Executive Cost Summary"
    ws_det = wb.create_sheet("Bill of Quantities")

    thin = Side(border_style="thin", color="D4D4D8")
    thick_top = Side(border_style="medium", color="18181B")
    cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)
    tot_border = Border(top=thick_top, bottom=thick_top, left=thin, right=thin)

    hdr_fill = PatternFill("solid", fgColor="18181B")
    sub_fill = PatternFill("solid", fgColor="F4F4F5")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True, color="18181B")
    reg_font = Font(name="Calibri", size=10, color="18181B")
    title_font = Font(name="Calibri", size=14, bold=True, color="18181B")
    cur_fmt = f'"{currency}"#,##0.00'

    # ---- Sheet 2: Bill of Quantities (Detailed) ----
    ws_det.views.sheetView[0].showGridLines = True
    ws_det["A1"] = f"BILL OF QUANTITIES — {doc_name or 'D/DOCK Project'}"
    ws_det["A1"].font = title_font
    ws_det["A2"] = f"Currency: {currency} · Contingency: {contingency_pct:.1f}% · O&P: {overhead_pct:.1f}% · VAT/BTW: {vat_pct:.1f}%"
    ws_det["A2"].font = Font(name="Calibri", size=9, color="52525B")

    hdr_row = 4
    for ci, col_name in enumerate(BOQ_COLUMNS, start=1):
        c = ws_det.cell(row=hdr_row, column=ci, value=col_name)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="left" if ci in (1, 2, 3, 10) else "right", vertical="center")
        c.border = cell_border
    ws_det.row_dimensions[hdr_row].height = 24

    items = boq_data.get("items") or []
    sections_order: list[str] = []
    r_idx = hdr_row + 1
    for it in items:
        sec = str(it.get("section") or "05 Custom")
        if sec not in sections_order:
            sections_order.append(sec)
        qty = float(it.get("qty") or 0.0)
        waste = float(it.get("waste_pct") or 0.0)
        ur = it.get("unit_rate")
        ur_val = float(ur) if ur not in (None, "") else None

        ws_det.cell(row=r_idx, column=1, value=sec)
        ws_det.cell(row=r_idx, column=2, value=it.get("code") or "")
        ws_det.cell(row=r_idx, column=3, value=it.get("description") or "")
        ws_det.cell(row=r_idx, column=4, value=it.get("unit") or "pcs")
        ws_det.cell(row=r_idx, column=5, value=qty).number_format = "#,##0.00"
        ws_det.cell(row=r_idx, column=6, value=waste / 100.0).number_format = "0.0%"
        ws_det.cell(row=r_idx, column=7, value=f"=ROUND(E{r_idx}*(1+F{r_idx}),2)").number_format = "#,##0.00"
        c_ur = ws_det.cell(row=r_idx, column=8, value=ur_val)
        c_ur.number_format = cur_fmt
        c_lt = ws_det.cell(row=r_idx, column=9, value=f'=IF(ISNUMBER(H{r_idx}),ROUND(G{r_idx}*H{r_idx},2),0)')
        c_lt.number_format = cur_fmt
        ws_det.cell(row=r_idx, column=10, value=it.get("source") or "")

        for ci in range(1, 11):
            cell = ws_det.cell(row=r_idx, column=ci)
            cell.font = reg_font
            cell.border = cell_border
            cell.alignment = Alignment(
                horizontal="left" if ci in (1, 2, 3, 10) else ("center" if ci == 4 else "right"),
                vertical="center",
                wrap_text=(ci == 3),
            )
        r_idx += 1

    last_data_row = max(hdr_row + 1, r_idx - 1)
    # Direct subtotal footer on Detailed sheet
    ws_det.cell(row=r_idx, column=3, value="DIRECT COST SUBTOTAL").font = bold_font
    c_sub = ws_det.cell(row=r_idx, column=9, value=f"=SUM(I{hdr_row + 1}:I{last_data_row})" if items else 0)
    c_sub.font = bold_font
    c_sub.number_format = cur_fmt
    for ci in range(1, 11):
        ws_det.cell(row=r_idx, column=ci).border = tot_border
        ws_det.cell(row=r_idx, column=ci).fill = sub_fill

    det_widths = [20, 14, 48, 8, 11, 10, 12, 14, 15, 18]
    for ci, w in enumerate(det_widths, start=1):
        ws_det.column_dimensions[get_column_letter(ci)].width = w
    ws_det.freeze_panes = f"A{hdr_row + 1}"

    # ---- Sheet 1: Executive Cost Summary ----
    ws_sum["A1"] = f"PROJECT COST SUMMARY — {doc_name or 'D/DOCK Project'}"
    ws_sum["A1"].font = title_font
    ws_sum["A2"] = "Generated from live Vectorworks Bill of Quantities takeoff"
    ws_sum["A2"].font = Font(name="Calibri", size=9, color="52525B")

    sum_headers = ["Section", "Line Items", "Priced Items", "Section Subtotal"]
    for ci, hname in enumerate(sum_headers, start=1):
        c = ws_sum.cell(row=4, column=ci, value=hname)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="left" if ci == 1 else "right", vertical="center")
        c.border = cell_border
    ws_sum.row_dimensions[4].height = 24

    sr = 5
    for sec in sections_order:
        ws_sum.cell(row=sr, column=1, value=sec).font = reg_font
        c_cnt = ws_sum.cell(row=sr, column=2, value=f'=COUNTIF(\'Bill of Quantities\'!$A${hdr_row + 1}:$A${last_data_row},A{sr})')
        c_pr = ws_sum.cell(row=sr, column=3, value=f'=COUNTIFS(\'Bill of Quantities\'!$A${hdr_row + 1}:$A${last_data_row},A{sr},\'Bill of Quantities\'!$H${hdr_row + 1}:$H${last_data_row},">0")')
        c_st = ws_sum.cell(row=sr, column=4, value=f'=SUMIF(\'Bill of Quantities\'!$A${hdr_row + 1}:$A${last_data_row},A{sr},\'Bill of Quantities\'!$I${hdr_row + 1}:$I${last_data_row})')
        c_st.number_format = cur_fmt
        for ci in range(1, 5):
            cell = ws_sum.cell(row=sr, column=ci)
            cell.border = cell_border
            cell.alignment = Alignment(horizontal="left" if ci == 1 else "right", vertical="center")
        sr += 1

    last_sec_row = max(5, sr - 1)
    sr += 1
    direct_row = sr
    ws_sum.cell(row=direct_row, column=1, value="Direct Cost Subtotal").font = bold_font
    c_dir = ws_sum.cell(row=direct_row, column=4, value=f"=SUM(D5:D{last_sec_row})" if sections_order else 0)
    c_dir.font = bold_font
    c_dir.number_format = cur_fmt
    for ci in range(1, 5):
        ws_sum.cell(row=direct_row, column=ci).border = cell_border
        ws_sum.cell(row=direct_row, column=ci).fill = sub_fill

    cont_row = direct_row + 1
    ws_sum.cell(row=cont_row, column=1, value=f"Contingency ({contingency_pct:.1f}%)").font = reg_font
    ws_sum.cell(row=cont_row, column=3, value=contingency_pct / 100.0).number_format = "0.0%"
    c_cont = ws_sum.cell(row=cont_row, column=4, value=f"=ROUND(D{direct_row}*C{cont_row},2)")
    c_cont.number_format = cur_fmt

    oh_row = cont_row + 1
    ws_sum.cell(row=oh_row, column=1, value=f"Overhead & Profit ({overhead_pct:.1f}%)").font = reg_font
    ws_sum.cell(row=oh_row, column=3, value=overhead_pct / 100.0).number_format = "0.0%"
    c_oh = ws_sum.cell(row=oh_row, column=4, value=f"=ROUND(D{direct_row}*C{oh_row},2)")
    c_oh.number_format = cur_fmt

    excl_row = oh_row + 1
    ws_sum.cell(row=excl_row, column=1, value="Total Excl. VAT / BTW").font = bold_font
    c_ex = ws_sum.cell(row=excl_row, column=4, value=f"=D{direct_row}+D{cont_row}+D{oh_row}")
    c_ex.font = bold_font
    c_ex.number_format = cur_fmt

    vat_row = excl_row + 1
    ws_sum.cell(row=vat_row, column=1, value=f"VAT / BTW ({vat_pct:.1f}%)").font = reg_font
    ws_sum.cell(row=vat_row, column=3, value=vat_pct / 100.0).number_format = "0.0%"
    c_vat = ws_sum.cell(row=vat_row, column=4, value=f"=ROUND(D{excl_row}*C{vat_row},2)")
    c_vat.number_format = cur_fmt

    grand_row = vat_row + 1
    ws_sum.cell(row=grand_row, column=1, value="GRAND TOTAL (INCL. VAT)").font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    c_gt = ws_sum.cell(row=grand_row, column=4, value=f"=D{excl_row}+D{vat_row}")
    c_gt.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    c_gt.number_format = cur_fmt
    for ci in range(1, 5):
        ws_sum.cell(row=grand_row, column=ci).fill = hdr_fill
        ws_sum.cell(row=grand_row, column=ci).border = tot_border
    ws_sum.row_dimensions[grand_row].height = 24

    for r_f in (cont_row, oh_row, excl_row, vat_row):
        for ci in range(1, 5):
            ws_sum.cell(row=r_f, column=ci).border = cell_border

    for ci, w in enumerate([34, 14, 14, 20], start=1):
        ws_sum.column_dimensions[get_column_letter(ci)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
