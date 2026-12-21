"""Unit tests for drawing list parsing (CSV & optional Excel .xlsx) and templates."""

from __future__ import annotations

import sys

import pytest

from vectorworks_mcp import sheets as SH


def test_csv_template_has_exact_canonical_headers_without_openpyxl(monkeypatch):
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    raw = SH.build_template_csv().decode("utf-8")
    first_line = raw.splitlines()[0]
    assert first_line == "Drawing Code,Drawing Name,Page Size,Orientation,Scale,DPI"
    parsed = SH.parse_drawing_list_bytes(raw.encode("utf-8"), "drawing-list-template.csv")
    assert len(parsed["rows"]) == 4
    assert parsed["rows"][0]["code"] == "A-101"
    assert parsed["rows"][0]["name"] == "Ground Floor Plan"
    assert parsed["rows"][0]["page_size"] == "A1"
    assert parsed["rows"][0]["orientation"] == "landscape"
    assert parsed["rows"][0]["scale"] == 50.0
    assert parsed["rows"][0]["dpi"] == 300
    assert parsed["rows"][3]["orientation"] == "portrait"
    assert parsed["rows"][3]["page_width_mm"] == 297.0
    assert parsed["rows"][3]["page_height_mm"] == 420.0


def test_csv_dutch_headers_semicolon_and_banner_rows(monkeypatch):
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    csv_text = (
        "Project;D/DOCK HQ;;;;\n"
        "Datum;2026-12-06;;;;\n"
        "Tekeningnummer;Omschrijving;Formaat;Oriëntatie;Schaal;Resolutie\n"
        "D-001;Begane Grond;ISO A1;Liggend;1:50;300\n"
        "D-002;Plafondplan;A2 staand;;1 : 100;150\n"
        "D-003;Detail Balie;1000x600 mm;Liggend;1/10;\n"
        "D-004;Voorblad;A3;Staand;n.v.t.;200\n"
    )
    parsed = SH.parse_drawing_list_bytes(csv_text.encode("utf-8-sig"), "tekeningenlijst.csv")
    assert parsed["header_row_index"] == 2
    assert parsed["detected_columns"]["code"] == "Tekeningnummer"
    assert parsed["detected_columns"]["name"] == "Omschrijving"
    assert parsed["detected_columns"]["size"] == "Formaat"
    assert parsed["detected_columns"]["orientation"] == "Oriëntatie"
    assert parsed["detected_columns"]["scale"] == "Schaal"
    assert parsed["detected_columns"]["dpi"] == "Resolutie"

    rows = parsed["rows"]
    assert len(rows) == 4
    assert rows[0]["code"] == "D-001"
    assert rows[0]["page_size"] == "A1"
    assert rows[0]["orientation"] == "landscape"
    assert rows[0]["scale"] == 50.0

    assert rows[1]["code"] == "D-002"
    assert rows[1]["page_size"] == "A2"
    assert rows[1]["orientation"] == "portrait"
    assert rows[1]["scale"] == 100.0
    assert rows[1]["dpi"] == 150

    assert rows[2]["code"] == "D-003"
    assert rows[2]["page_size"] == "Custom"
    assert rows[2]["page_width_mm"] == 1000.0
    assert rows[2]["page_height_mm"] == 600.0
    assert rows[2]["scale"] == 10.0
    assert rows[2]["dpi"] == 300

    assert rows[3]["code"] == "D-004"
    assert rows[3]["scale"] is None
    assert rows[3]["orientation"] == "portrait"


def test_csv_english_short_synonyms():
    csv_text = "Nr,Description,Paper,Scale\nA-10,Plan,A1,1:100\nA-20,Section,A3P,50\n"
    parsed = SH.parse_drawing_list_bytes(csv_text.encode("utf-8"), "list.csv")
    assert parsed["detected_columns"]["code"] == "Nr"
    assert parsed["detected_columns"]["name"] == "Description"
    assert parsed["detected_columns"]["size"] == "Paper"
    assert parsed["detected_columns"]["scale"] == "Scale"
    assert parsed["rows"][0]["code"] == "A-10"
    assert parsed["rows"][1]["orientation"] == "portrait"
    assert parsed["rows"][1]["scale"] == 50.0


def test_csv_without_headers_falls_back_with_warning():
    csv_text = "A-01,Floor Plan,A1,1:50\nA-02,Ceiling,A2,1:100\n"
    parsed = SH.parse_drawing_list_bytes(csv_text.encode("utf-8"), "nohdr.csv")
    assert parsed["header_row_index"] == -1
    assert parsed["warnings"]
    assert len(parsed["rows"]) == 2
    assert parsed["rows"][0]["code"] == "A-01"


def test_xlsx_raises_clear_pip_install_openpyxl_error_when_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    with pytest.raises(SH.MissingExcelDependencyError) as exc_info:
        SH.parse_drawing_list_bytes(b"PK\x03\x04fake", "drawings.xlsx")
    assert "pip install openpyxl" in str(exc_info.value)

    with pytest.raises(SH.MissingExcelDependencyError) as exc_info2:
        SH.build_template_xlsx()
    assert "pip install openpyxl" in str(exc_info2.value)


def test_xlsx_roundtrip_if_openpyxl_available():
    openpyxl = pytest.importorskip("openpyxl")
    assert openpyxl is not None
    raw = SH.build_template_xlsx()
    assert raw[:2] == b"PK"
    parsed = SH.parse_drawing_list_bytes(raw, "template.xlsx")
    assert parsed["raw_headers"] == SH.TEMPLATE_COLUMNS
    assert len(parsed["rows"]) == 4
    assert parsed["rows"][0]["code"] == "A-101"


def test_drawing_register_csv_and_xlsx(monkeypatch):
    sample_sheets = [
        {
            "name": "A-101",
            "sheet_title": "Ground Floor Plan",
            "page_size": "A1",
            "orientation": "landscape",
            "page_width_mm": 841.0,
            "page_height_mm": 594.0,
            "dpi": 300,
            "viewport_count": 2,
            "has_title_block": True,
            "title_block_style": "DDOCK TITLE BLOCK ",
        },
        {
            "name": "A-102",
            "sheet_title": "Details",
            "page_size": "A3",
            "orientation": "portrait",
            "page_width_mm": 297.0,
            "page_height_mm": 420.0,
            "dpi": 150,
            "viewport_count": 0,
            "has_title_block": False,
            "title_block_style": "",
        },
    ]

    # CSV register works with openpyxl blocked
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    csv_text = SH.build_register_csv(sample_sheets).decode("utf-8")
    lines = csv_text.splitlines()
    assert lines[0] == "Drawing Code,Drawing Name,Page Size,Orientation,Width (mm),Height (mm),DPI,Viewports,Title Block"
    assert "A-101,Ground Floor Plan,A1,Landscape,841.0,594.0,300,2,DDOCK TITLE BLOCK" in lines[1]
    assert "A-102,Details,A3,Portrait,297.0,420.0,150,0," in lines[2]

    with pytest.raises(SH.MissingExcelDependencyError) as exc_info:
        SH.build_register_xlsx(sample_sheets, doc_name="HQ.vwx")
    assert "pip install openpyxl" in str(exc_info.value)


def test_drawing_register_xlsx_if_openpyxl_available():
    openpyxl = pytest.importorskip("openpyxl")
    import io

    raw = SH.build_register_xlsx(
        [{"name": "00-ES", "sheet_title": "Existing", "page_size": "A1", "orientation": "landscape", "page_width_mm": 841.0, "page_height_mm": 594.0, "dpi": 300, "viewport_count": 1, "has_title_block": True, "title_block_style": "DDOCK TITLE BLOCK "}],
        doc_name="Studio.vwx",
    )
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    assert list(rows[0]) == SH.REGISTER_COLUMNS
    assert rows[1][0] == "00-ES"
    assert rows[1][1] == "Existing"
    assert rows[1][6] == 300
    assert rows[1][8] == "DDOCK TITLE BLOCK"
