"""Comprehensive unit & integration tests for the 9-category Drawing Statistics Engine."""

from __future__ import annotations

import pytest

from vectorworks_mcp.server import REGISTERED_TOOLS
from vectorworks_mcp.stats import (
    compute_delta,
    compute_drawing_stats,
    doc_slug,
    format_markdown_summary,
    list_snapshots,
    save_snapshot,
)


def _sample_raw_inventory() -> dict:
    """Realistic raw `drawing_stats` output matching `vw_runtime/cmd_stats.py` schema."""
    return {
        "doc": {
            "file": "HQ Floor 03.vwx",
            "file_path": "/projects/HQ Floor 03.vwx",
            "file_size_bytes": 14_500_000,
            "units": {"upi": 25.4, "length_mark": "mm", "area_mark": "sq m", "unit_to_m": 0.001, "unit_to_mm": 1.0},
            "timestamp": 1764694800.0,
            "design_layers": [
                {"name": "01 Floor Plan", "visibility": "visible", "scale": 50.0, "elevation": 0.0, "wall_height": 3.0},
            ],
            "sheet_layers": [{"name": "A-101 Plan", "visibility": "visible"}],
        },
        "spaces": [
            {
                "uuid": "sp-1",
                "name": "Open Office North",
                "number": "1.01",
                "level": "01 Floor Plan",
                "area_m2": 120.0,
                "perimeter_m": 44.0,
                "ceiling_height_m": 3.0,
                "volume_m3": 360.0,
                "function": "Office",
                "department": "Design",
                "finish_floor": "Carpet Tile A",
                "finish_wall": "White Paint",
                "finish_ceiling": "Acoustic Baffle",
                "capacity": 12,
                "code_occupant_load": 15,
                "bbox_m": [0.0, 0.0, 12.0, 10.0],
                "source_type": "Space PIO",
            },
            {
                "uuid": "sp-2",
                "name": "Boardroom",
                "number": "1.02",
                "level": "01 Floor Plan",
                "area_m2": 32.0,
                "perimeter_m": 24.0,
                "ceiling_height_m": 3.0,
                "volume_m3": 96.0,
                "function": "Meeting",
                "department": "Shared",
                "finish_floor": "Oak Wood",
                "finish_wall": "Acoustic Panel",
                "finish_ceiling": "Gypsum",
                "capacity": 8,
                "code_occupant_load": 10,
                "bbox_m": [12.0, 0.0, 16.0, 8.0],
                "source_type": "Space PIO",
            },
            {
                "uuid": "sp-3",
                "name": "Phone Booth A",
                "number": "1.03",
                "level": "01 Floor Plan",
                "area_m2": 3.0,
                "perimeter_m": 7.0,
                "ceiling_height_m": 2.4,
                "volume_m3": 7.2,
                "function": "Focus",
                "department": "Shared",
                "finish_floor": "Carpet Tile A",
                "finish_wall": None,
                "finish_ceiling": None,
                "capacity": 1,
                "code_occupant_load": None,
                "bbox_m": [12.0, 8.0, 14.0, 9.5],
                "source_type": "Space PIO",
            },
            {
                "uuid": "sp-4",
                "name": "Empty Meeting Room",
                "number": "1.04",
                "level": "01 Floor Plan",
                "area_m2": 15.0,
                "perimeter_m": 16.0,
                "ceiling_height_m": 3.0,
                "volume_m3": 45.0,
                "function": "Meeting",
                "department": "Shared",
                "finish_floor": None,
                "finish_wall": None,
                "finish_ceiling": None,
                "capacity": 4,
                "code_occupant_load": None,
                "bbox_m": [16.0, 0.0, 20.0, 4.0],
                "source_type": "Space PIO",
            },
        ],
        "ffe": [
            {
                "uuid": "f-1",
                "name": "Task Chair Ergonomic",
                "class": "82-1_LooseFurniture_Seating",
                "layer": "01 Floor Plan",
                "type_name": "Symbol",
                "is_3d": True,
                "bbox_m": [1.0, 1.0, 1.6, 1.6],
                "center_m": [1.3, 1.3],
                "records": {"FF&E": {"Product": "TC-01"}},
                "product_id": "TC-01",
                "manufacturer": "Vitra",
                "category": "Seating",
                "status": "specified",
                "price": 650.0,
                "seat_type": "assigned",
                "seat_count": 1,
                "epd_gwp": 45.5,
                "has_epd": True,
                "certification": "C2C Silver",
                "reused": False,
                "finish": "Anthracite",
            },
            {
                "uuid": "f-2",
                "name": "Task Chair Ergonomic",
                "class": "82-1_LooseFurniture_Seating",
                "layer": "01 Floor Plan",
                "type_name": "Symbol",
                "is_3d": True,
                "bbox_m": [2.0, 1.0, 2.6, 1.6],
                "center_m": [2.3, 1.3],
                "records": {"FF&E": {"Product": "TC-01"}},
                "product_id": "TC-01",
                "manufacturer": "Vitra",
                "category": "Seating",
                "status": "ordered",
                "price": 650.0,
                "seat_type": "assigned",
                "seat_count": 1,
                "epd_gwp": 45.5,
                "has_epd": True,
                "certification": "C2C Silver",
                "reused": True,
                "finish": "Anthracite",
            },
            {
                "uuid": "f-3",
                "name": "Conference Chair",
                "class": "82-1_LooseFurniture_Seating",
                "layer": "01 Floor Plan",
                "type_name": "Symbol",
                "is_3d": True,
                "bbox_m": [13.0, 2.0, 13.6, 2.6],
                "center_m": [13.3, 2.3],
                "records": {},
                "product_id": "CC-08",
                "manufacturer": "Hay",
                "category": "Seating",
                "status": "concept",
                "price": 420.0,
                "seat_type": "bookable",
                "seat_count": 8,
                "epd_gwp": 120.0,
                "has_epd": True,
                "certification": "FSC",
                "reused": False,
                "finish": "Oak",
            },
            {
                "uuid": "f-4",
                "name": "Workstation Desk 1600",
                "class": "82-2_LooseFurniture_Tables",
                "layer": "01 Floor Plan",
                "type_name": "Symbol",
                "is_3d": True,
                "bbox_m": [1.0, 2.0, 2.6, 2.8],
                "center_m": [1.8, 2.4],
                "records": {},
                "product_id": "DK-160",
                "manufacturer": "Ahrend",
                "category": "Tables & Desks",
                "status": "specified",
                "price": 900.0,
                "seat_type": None,
                "seat_count": None,
                "epd_gwp": None,
                "has_epd": False,
                "certification": None,
                "reused": True,
                "finish": "Birch",
            },
        ],
        "ffe_total_count": 4,
        "ffe_truncated": False,
        "partitions_openings_finishes": {
            "walls": [
                {"uuid": "w-1", "class": "22-1_InternalWalls_NonLoad", "layer": "01 Floor Plan", "length_m": 10.0, "thickness_m": 0.15, "height_m": 3.0, "area_m2": 30.0, "style_name": "Gyproc 150"},
                {"uuid": "w-2", "class": "31_ExternalWallOpenings_Windows", "layer": "01 Floor Plan", "length_m": 6.0, "thickness_m": 0.10, "height_m": 3.0, "area_m2": 18.0, "style_name": "Glass Partition"},
            ],
            "doors": [
                {"uuid": "d-1", "class": "32-3_InternalDoors_Leaves", "layer": "01 Floor Plan", "door_type": "Single Swing", "width_m": 0.9, "height_m": 2.3, "glazing_area_m2": 0.5},
            ],
            "windows": [
                {"uuid": "win-1", "class": "31_ExternalWallOpenings_Windows", "layer": "01 Floor Plan", "width_m": 2.4, "height_m": 2.0, "glazing_area_m2": 3.84},
            ],
            "slabs_finishes": [
                {"uuid": "sl-1", "class": "43_FloorFinishes", "layer": "01 Floor Plan", "kind": "slab", "area_m2": 200.0, "perim_m": 60.0, "finish": "Concrete Slab"},
            ],
        },
        "mep_lighting": {
            "lighting": [
                {"uuid": "l-1", "name": "Linear LED 1200", "class": "63_Lighting", "layer": "01 Floor Plan", "center_m": [3.0, 3.0], "wattage_w": 36.0, "illuminance_target": 500.0, "illuminance_actual": 510.0},
                {"uuid": "l-2", "name": "Linear LED 1200", "class": "63_Lighting", "layer": "01 Floor Plan", "center_m": [13.0, 3.0], "wattage_w": 36.0, "illuminance_target": 500.0, "illuminance_actual": 490.0},
            ],
            "power_data": [
                {"uuid": "p-1", "name": "Floorbox 4xWCD", "class": "60_Power", "layer": "01 Floor Plan", "center_m": [2.0, 2.0], "kind": "power"},
                {"uuid": "p-2", "name": "RJ45 Twin", "class": "64_Data", "layer": "01 Floor Plan", "center_m": [2.1, 2.0], "kind": "data"},
            ],
        },
        "health": {
            "total_objects": 50,
            "by_dimension": {"2d": 15, "3d": 20, "hybrid_symbol": 10, "annotation_text_dim": 5, "other": 0},
            "default_class_objects": 5,
            "total_classes": 12,
            "non_standard_classes": ["A-MISC"],
            "defined_symbols_count": 8,
            "used_symbols_count": 4,
            "unused_symbols": ["Old Chair", "Legacy Table"],
            "unused_symbols_total": 4,
            "objects_with_records": 20,
            "objects_with_product_id": 4,
            "objects_with_finish": 6,
        },
    }


def _assert_provenance(metric: dict) -> None:
    for key in ("value", "unit", "source", "method", "exclusions", "model_version", "timestamp", "confidence"):
        assert key in metric, f"Missing provenance key {key!r} in {metric}"
    assert metric["confidence"] in ("high", "medium", "low", "unavailable")


def test_full_nine_categories_and_provenance(isolated_data_dir):
    del isolated_data_dir
    raw = _sample_raw_inventory()
    report = compute_drawing_stats(raw, area_standard="BOMA", planned_fte=20, save_snapshot_flag=False)

    # Top-level doc & provenance
    assert report["doc"]["file"] == "HQ Floor 03.vwx"
    assert report["doc"]["timestamp"].endswith("+00:00")
    assert report["provenance"]["area_standard"] == "BOMA"
    assert "BOMA" in report["provenance"]["area_standard_note"]

    # Headline set with mandatory provenance
    hl = report["headline"]
    assert hl["area_standard"] == "BOMA"
    for k in ("gfa_m2", "nua_m2", "nua_gfa_ratio", "total_seats", "m2_per_seat", "room_counts_by_type", "ffe_pieces", "unique_products", "data_completeness_pct"):
        _assert_provenance(hl[k])

    assert hl["nua_m2"]["value"] == 170.0
    assert hl["gfa_m2"]["value"] == 200.0
    assert hl["nua_gfa_ratio"]["value"] == 0.85
    assert hl["room_count"] == 4
    assert hl["total_seats"]["value"] >= 10  # 1 + 1 + 8 + desk(1) = 11
    assert hl["ffe_pieces"]["value"] == 4
    assert hl["unique_products"]["value"] == 3

    sec = report["sections"]
    # 1. Space & Area
    assert set(sec["space_and_area"]["room_counts_by_type"]["value"].keys()) >= {"workstations", "meeting", "focus"}
    assert sec["space_and_area"]["room_counts_by_capacity"]["value"]["8-person"] == 1

    # 2. Capacity & Density
    cap = sec["capacity_and_density"]
    assert cap["m2_per_fte"]["value"] == round(170.0 / 20, 2)
    assert cap["code_occupant_load"]["value"] == 25  # strictly separate from planned seats
    assert cap["workplace_ratios"]["seats_per_meeting_room"]["value"] is not None
    assert cap["workplace_ratios"]["phone_booths_per_100"]["value"] is not None
    assert cap["workplace_ratios"]["desk_sharing_ratio"]["value"] is not None

    # 3. FF&E + Room completeness flag for Empty Meeting Room
    ffe = sec["ffe"]
    assert ffe["total_cost"]["value"] == 2620.0
    assert any("Empty Meeting Room" in fl["room"] for fl in ffe["room_completeness_flags"])

    # 4. Finishes, Partitions & Openings
    fpo = sec["finishes_partitions_openings"]
    assert fpo["partition_lengths_m"]["value"]["solid"] == 10.0
    assert fpo["partition_lengths_m"]["value"]["glazed"] == 6.0
    assert fpo["wall_area_m2"]["value"] == 48.0
    assert fpo["glazing_area_m2"]["value"] == 4.34

    # 5. Lighting, Power & Data (using cmd_stats keys lighting / power_data!)
    mep = sec["lighting_power_data"]
    assert mep["luminaire_count"]["value"] == 2
    assert mep["lighting_w_per_m2"]["value"] == round(72.0 / 170.0, 2)
    assert mep["outlets_by_kind"]["value"]["power"] == 1
    assert mep["outlets_by_kind"]["value"]["data"] == 1
    assert len(mep["illuminance"]["value"]) == 2

    # 6. Sustainability
    sus = sec["sustainability"]
    assert sus["gwp_total_kg_co2e"]["value"] == 211.0
    assert sus["epd_coverage_pct"]["value"] == 75.0
    assert sus["certification_pct"]["value"] == 75.0
    assert sus["reused_vs_new"]["value"] == {"reused": 2, "new": 2, "reused_pct": 50.0}

    # 7. Model Health
    mh = sec["model_health"]
    assert mh["non_default_class_pct"]["value"] == 90.0
    assert mh["hygiene"]["unused_symbols_count"] == 4  # respects unused_symbols_total
    assert mh["hygiene"]["total_classes"] == 12
    assert mh["dimension_split"]["value"]["hybrid_symbol"] == 10

    # Markdown summary
    md = format_markdown_summary(report)
    assert "HQ Floor 03.vwx" in md
    assert "BOMA" in md


def test_sparse_drawing_reports_honest_unavailable(isolated_data_dir):
    del isolated_data_dir
    raw = {
        "doc": {"file": "EmptyDraft.vwx", "timestamp": 1764694800.0, "design_layers": [], "sheet_layers": []},
        "spaces": [],
        "ffe": [],
        "ffe_total_count": 0,
        "partitions_openings_finishes": {"walls": [], "doors": [], "windows": [], "slabs_finishes": []},
        "mep_lighting": {"lighting": [], "power_data": []},
        "health": {"total_objects": 0, "by_dimension": {}},
    }
    report = compute_drawing_stats(raw)
    hl = report["headline"]
    assert hl["gfa_m2"]["value"] is None and hl["gfa_m2"]["confidence"] == "unavailable"
    assert hl["nua_m2"]["value"] is None and hl["nua_m2"]["confidence"] == "unavailable"
    assert hl["m2_per_seat"]["value"] is None and hl["m2_per_seat"]["confidence"] == "unavailable"
    assert report["sections"]["sustainability"]["gwp_total_kg_co2e"]["confidence"] == "unavailable"
    assert report["sections"]["lighting_power_data"]["lighting_w_per_m2"]["confidence"] == "unavailable"
    assert "Needs model data" in report["markdown_summary"]


def test_snapshot_persistence_and_version_deltas(isolated_data_dir):
    del isolated_data_dir
    assert doc_slug("Project: HQ Floor 03.vwx") == "project_hq_floor_03"

    raw_v1 = _sample_raw_inventory()
    r1 = compute_drawing_stats(raw_v1, save_snapshot_flag=True, snapshot_label="SD Baseline")
    assert r1["sections"]["version_delta"]["has_previous"] is False
    assert r1["sections"]["version_delta"]["saved_snapshot"]["label"] == "SD Baseline"
    assert r1["sections"]["version_delta"]["history_count"] == 1

    # Modify drawing: add another room (+25 m²) and 2 more chairs
    raw_v2 = _sample_raw_inventory()
    raw_v2["spaces"].append(
        {
            "uuid": "sp-5",
            "name": "Lounge",
            "number": "1.05",
            "level": "01 Floor Plan",
            "area_m2": 25.0,
            "perimeter_m": 20.0,
            "ceiling_height_m": 3.0,
            "volume_m3": 75.0,
            "function": "Lounge",
            "source_type": "Space PIO",
        }
    )
    raw_v2["ffe"].append(
        {
            "uuid": "f-5",
            "name": "Lounge Sofa 3-Seat",
            "class": "82-1_LooseFurniture_Seating",
            "layer": "01 Floor Plan",
            "seat_type": "lounge",
            "seat_count": 3,
            "product_id": "LS-03",
        }
    )
    raw_v2["ffe_total_count"] = 5

    r2 = compute_drawing_stats(raw_v2, save_snapshot_flag=True, snapshot_label="DD Rev 1")
    vd = r2["sections"]["version_delta"]
    assert vd["has_previous"] is True
    assert vd["previous_version"] == "SD Baseline"
    assert vd["deltas"]["nua_m2"] == 25.0
    assert vd["deltas"]["total_seats"] == 3
    assert vd["deltas"]["room_count"] == 1
    assert "NUA +25.0 m²" in vd["summary"]
    assert "since SD Baseline" in vd["summary"]

    hist = list_snapshots("HQ Floor 03.vwx")
    assert hist["count"] == 2
    all_docs = list_snapshots()
    assert all_docs["document_count"] == 1


def test_mcp_drawing_stats_and_history_tools(wired_mock_bridge):
    _srv, state = wired_mock_bridge
    raw = _sample_raw_inventory()

    def handler(req):
        if req.get("method") == "run_command" and (req.get("params") or {}).get("command") == "drawing_stats":
            return {"ok": True, "result": raw}
        return {"ok": True, "result": {}}

    state["handler"] = handler

    # Invalid area standard rejected
    bad = REGISTERED_TOOLS["vw_drawing_stats"](area_standard="UNKNOWN")
    assert bad["ok"] is False and bad["error"]["code"] == "invalid_params"

    # Valid call + snapshot save
    res = REGISTERED_TOOLS["vw_drawing_stats"](
        area_standard="IPMS",
        planned_fte=25,
        gross_area_override=215.0,
        save_snapshot=True,
        snapshot_label="IPMS Check",
    )
    assert res["ok"] is True
    assert res["headline"]["area_standard"] == "IPMS"
    assert res["headline"]["gfa_m2"]["value"] == 215.0
    assert res["headline"]["gfa_m2"]["confidence"] == "high"

    # History tool returns saved snapshot
    hist = REGISTERED_TOOLS["vw_stats_history"](doc_name="HQ Floor 03.vwx")
    assert hist["ok"] is True
    assert hist["count"] == 1
    assert hist["snapshots"][0]["label"] == "IPMS Check"
