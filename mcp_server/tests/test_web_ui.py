"""Unit & integration tests for the Local Web Control Panel (`vectorworks_mcp.web_ui`)."""

from __future__ import annotations

import base64
import socket

from starlette.testclient import TestClient

from vectorworks_mcp.client import VWClient, set_client
from vectorworks_mcp.server import parse_args
from vectorworks_mcp.web_ui import CONTROL_PANEL_HTML, create_web_app

PANEL_BASE_URL = "http://127.0.0.1:8766"
TEST_TOKEN = "test-panel-token"


def panel_client(app=None, *, token: str | None = TEST_TOKEN, **kwargs) -> TestClient:
    """TestClient that behaves like the real panel page: loopback host + token header."""
    headers = {"X-VW-Panel-Token": token} if token else {}
    headers.update(kwargs.pop("headers", {}))
    return TestClient(app or create_web_app(token=TEST_TOKEN), base_url=PANEL_BASE_URL, headers=headers, **kwargs)


def test_index_html_has_no_external_cdn_dependencies():
    with panel_client() as tc:
        resp = tc.get("/")
        assert resp.status_code == 200
        html = resp.text
        assert "Vectorworks Studio Control Panel" in html
        assert "https://" not in html
        assert "http://" not in html
        assert "cdn." not in html.lower()
        assert html == CONTROL_PANEL_HTML.replace("__PANEL_TOKEN__", TEST_TOKEN)
        assert '<meta name="vw-panel-token" content="test-panel-token">' in html
        # Architectural Studio Monochrome UI design tokens & Statistics default view
        assert "#F6F6F4" in html
        assert "#F9F9F8" in html
        assert "#111111" in html
        assert "#E85D44" not in html
        # Red accent (light + dark themes)
        assert "--accent: #D92D20;" in html
        assert "--accent: #F04438;" in html
        assert "#18181B" in html
        assert "Drawing Statistics" in html
        assert "donutChartHost" in html
        assert "barChartHost" in html
        assert "btnRfiCaptureAndSave" in html
        assert "stampRfiOnPng" in html


def test_status_when_vectorworks_offline():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        unused_port = s.getsockname()[1]

    old_client = VWClient()
    set_client(VWClient(host="127.0.0.1", port=unused_port, timeout_s=1.0))
    try:
        with panel_client() as tc:
            resp = tc.get("/api/status")
            assert resp.status_code == 200
            data = resp.json()
            assert data["ok"] is True
            assert data["connected"] is False
            assert "Vectorworks 2026" in data["hint"]
    finally:
        set_client(old_client)


def test_status_and_all_control_panel_api_routes_connected(wired_mock_bridge):
    srv, state = wired_mock_bridge
    fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    b64 = base64.b64encode(fake_png).decode("ascii")

    def custom_handler(req):
        method = req.get("method")
        params = req.get("params") or {}
        if method == "ping":
            return {"ok": True, "result": {"pong": True, "plugin_version": "3.1.0", "port": 9878, "pid": 42}}
        if method == "host_info":
            return {
                "ok": True,
                "result": {
                    "product_name": "Vectorworks 2026",
                    "product_version": "31.4.0",
                    "doc_name": "Studio.vwx",
                    "units": {"unit_mark": "mm"},
                },
            }
        if method == "capture_viewport":
            return {"ok": True, "result": {"mime_type": "image/png", "size_bytes": len(fake_png), "base64": b64}}
        if method == "get_viewport_auto_update":
            return {
                "ok": True,
                "result": {
                    "enabled": False,
                    "interval_sec": 60.0,
                    "sheet_layer": "",
                    "only_out_of_date": True,
                    "stats": {"total_ticks": 0, "total_updated": 0, "last_skipped_reason": ""},
                },
            }
        if method == "set_viewport_auto_update":
            return {
                "ok": True,
                "result": {
                    "enabled": params.get("enabled", False),
                    "interval_sec": params.get("interval_sec", 60.0),
                    "sheet_layer": params.get("sheet_layer", ""),
                    "only_out_of_date": params.get("only_out_of_date", True),
                    "stats": {"total_ticks": 1, "total_updated": 2, "last_skipped_reason": ""},
                },
            }
        if method == "execute_python":
            return {"ok": True, "result": {"result": {"answer": 42}, "stdout": "hi\n", "stderr": ""}, "stdout": "hi\n", "stderr": ""}
        if method == "run_command":
            cmd = params.get("command")
            args = params.get("args") or {}
            if cmd == "list_layers":
                return {
                    "ok": True,
                    "result": {
                        "active_layer": "00 Furniture Plan",
                        "layers": [
                            {"name": "00 Furniture Plan", "layer_type": "design"},
                            {"name": "A-101 Plan", "layer_type": "sheet"},
                        ],
                    },
                }
            if cmd == "list_classes":
                return {"ok": True, "result": {"active_class": "None", "classes": ["None", "Dimension"]}}
            return {"ok": True, "result": {"echo_command": cmd, "echo_args": args}}
        return {"ok": True, "result": {"echo_method": method, "echo_params": params}}

    state["handler"] = custom_handler

    with panel_client() as tc:
        # 1. GET /api/status
        r = tc.get("/api/status")
        assert r.status_code == 200
        st = r.json()
        assert st["connected"] is True
        assert st["host_info"]["doc_name"] == "Studio.vwx"
        assert st["layers_info"]["active_layer"] == "00 Furniture Plan"
        assert st["auto_update"]["enabled"] is False

        # 2. POST /api/capture
        r = tc.post("/api/capture", json={"view": "right_iso", "render_mode": "shaded", "update_viewports": True})
        assert r.status_code == 200
        cap = r.json()
        assert cap["ok"] is True
        assert cap["base64"] == b64
        assert cap["mime_type"] == "image/png"

        # 3. POST /api/view
        r = tc.post("/api/view", json={"view": "top_plan", "render_mode": "wireframe", "fit_to_objects": True})
        assert r.status_code == 200
        assert r.json()["ok"] is True

        # 4. POST /api/auto-update
        r = tc.post("/api/auto-update", json={"enabled": True, "interval_sec": 30, "sheet_layer": "A-101 Plan", "run_now": True})
        assert r.status_code == 200
        au = r.json()
        assert au["ok"] is True
        assert au["enabled"] is True
        assert au["interval_sec"] == 30.0
        assert au["stats"]["total_updated"] == 2

        # 5. POST /api/update-viewports
        r = tc.post("/api/update-viewports", json={"layer": "A-101 Plan"})
        assert r.status_code == 200
        assert r.json()["echo_command"] == "update_viewports"

        # 6. POST /api/create-viewport (valid + reserved-layer guard)
        r_bad = tc.post("/api/create-viewport", json={"sheet_layer": "00 Existing Situation"})
        assert r_bad.status_code == 400
        assert r_bad.json()["error"]["code"] == "reserved_layer"

        r_vp = tc.post(
            "/api/create-viewport",
            json={
                "sheet_layer": "A-101 Plan",
                "scale": 50,
                "view": "top_plan",
                "render_mode": "wireframe",
                "drawing_number": "1",
                "drawing_title": "Plan",
                "visible_layers": ["00 Furniture Plan"],
                "auto_crop": True,
            },
        )
        assert r_vp.status_code == 200
        assert r_vp.json()["echo_command"] == "create_viewport"
        assert r_vp.json()["echo_args"]["drawing_number"] == "1"

        # 7. POST /api/audit
        r_aud = tc.post("/api/audit", json={"kind": "class_style_audit"})
        assert r_aud.status_code == 200
        assert r_aud.json()["echo_command"] == "class_style_audit"

        r_aud_bad = tc.post("/api/audit", json={"kind": "delete_objects"})
        assert r_aud_bad.status_code == 400

        # 8. POST /api/cleanup (dry_run defaults True)
        r_cln = tc.post("/api/cleanup", json={"action": "class_style"})
        assert r_cln.status_code == 200
        assert r_cln.json()["echo_args"]["dry_run"] is True
        assert srv.requests[-1]["params"]["wrap_undo"] is False

        # 9. POST /api/export-pdf (native headless export_pdf)
        r_pdf = tc.post("/api/export-pdf", json={"path": "/tmp/out.pdf", "layer": "A-101 Plan"})
        assert r_pdf.status_code == 200
        assert r_pdf.json()["echo_method"] == "export_pdf"
        assert r_pdf.json()["echo_params"]["path"] == "/tmp/out.pdf"
        assert r_pdf.json()["echo_params"]["layer"] == "A-101 Plan"

        # 10. POST /api/python
        r_py = tc.post("/api/python", json={"code": "result = {'answer': 42}"})
        assert r_py.status_code == 200
        assert r_py.json()["result"] == {"answer": 42}
        assert r_py.json()["stdout"] == "hi\n"


def test_cli_ui_flags_parse_cleanly():
    args = parse_args(["--ui", "--ui-port", "8799", "--no-browser"])
    assert args.ui is True
    assert args.ui_port == 8799
    assert args.no_browser is True


def test_publish_sheets_multi_export_and_sanitization(wired_mock_bridge, tmp_path):
    srv, state = wired_mock_bridge
    exported_calls: list[dict] = []
    updated_layers: list[str] = []

    def handler(req):
        method = req.get("method")
        params = req.get("params") or {}
        if method == "host_info":
            return {"ok": True, "result": {"doc_name": "Project Nova: Main.vwx"}}
        if method == "export_pdf":
            exported_calls.append(params)
            from pathlib import Path

            p = Path(params["path"])
            p.write_bytes(b"%PDF-1.4\n" + b"0" * 120)
            return {"ok": True, "result": {"path": str(p), "exists": True, "size_bytes": p.stat().st_size}}
        if method == "run_command":
            cmd = params.get("command")
            args = params.get("args") or {}
            if cmd == "update_viewports":
                updated_layers.append(args.get("layer"))
                return {"ok": True, "result": {"updated": 2, "found": 2}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    out_dir = tmp_path / "exports"

    with panel_client() as tc:
        # Empty sheets rejected
        r_empty = tc.post("/api/publish-sheets", json={"sheets": [], "output_dir": str(out_dir)})
        assert r_empty.status_code == 400

        # Publish two sheets including unsafe characters (/ and :) and ../ traversal attempt
        r = tc.post(
            "/api/publish-sheets",
            json={
                "sheets": ["A-101 / Ground:Plan", "../A-102 Ceiling"],
                "output_dir": str(out_dir),
                "prefix_doc": True,
                "update_viewports": True,
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert data["succeeded"] == 2
        assert data["failed"] == 0
        assert updated_layers == ["A-101 / Ground:Plan", "../A-102 Ceiling"]
        assert len(exported_calls) == 2

        for item in data["published"]:
            assert item["ok"] is True
            assert item["size_bytes"] > 100
            assert "/" not in item["filename"]
            assert ":" not in item["filename"]
            assert ".." not in item["filename"]
            assert item["filename"].startswith("Project Nova- Main_")
            assert item["path"].startswith(str(out_dir.resolve()))


def test_clean_drawing_analyze_and_run_dry_and_apply(wired_mock_bridge):
    srv, state = wired_mock_bridge
    seen_commands: list[tuple[str, dict, bool]] = []

    def handler(req):
        method = req.get("method")
        params = req.get("params") or {}
        if method == "run_command":
            cmd = params.get("command")
            args = params.get("args") or {}
            wrap = bool(params.get("wrap_undo", False))
            seen_commands.append((cmd, args, wrap))
            if cmd == "class_usage":
                return {
                    "ok": True,
                    "result": {
                        "classes": [
                            "None",
                            "Dimension",
                            "22 INNER WALL-metalstud",
                            "A-WALL-METALSTUD",
                            "72 MILLWORK-new",
                            "Brand_WBDBO_90",
                            "Finish_WF04_Paint",
                            "ZZZ_MYSTERY_LAYER",
                        ],
                        "usage": {
                            "None": {"layer_objects": 5, "symdef_objects": 0},
                            "Dimension": {"layer_objects": 3, "symdef_objects": 0},
                            "22 INNER WALL-metalstud": {"layer_objects": 20, "symdef_objects": 0},
                            "A-WALL-METALSTUD": {"layer_objects": 14, "symdef_objects": 2},
                            "72 MILLWORK-new": {"layer_objects": 8, "symdef_objects": 4},
                            "Brand_WBDBO_90": {"layer_objects": 6, "symdef_objects": 0},
                            "Finish_WF04_Paint": {"layer_objects": 4, "symdef_objects": 0},
                            "ZZZ_MYSTERY_LAYER": {"layer_objects": 2, "symdef_objects": 0},
                        },
                    },
                }
            return {"ok": True, "result": {"echo_command": cmd, "echo_args": args}}
        return {"ok": True, "result": {}}

    state["handler"] = handler

    with panel_client() as tc:
        # 1. Analyze
        r_an = tc.post("/api/clean-drawing/analyze", json={})
        assert r_an.status_code == 200
        an = r_an.json()
        assert an["ok"] is True
        assert an["existing_standard_count"] == 1
        assert len(an["standard_classes"]) == 140
        assert len(an["standard_class_groups"]) == 30
        sources = {it["source"]: it for it in an["non_standard"]}
        assert "None" not in sources
        assert "Dimension" not in sources
        assert "22 INNER WALL-metalstud" not in sources
        assert sources["A-WALL-METALSTUD"]["suggested_target"] == "22 INNER WALL-metalstud"
        assert sources["72 MILLWORK-new"]["suggested_target"] == "72 MILLWORK-new furniture"
        assert sources["72 MILLWORK-new"]["confidence"] == "high"
        assert sources["Brand_WBDBO_90"]["suggested_target"] == "09 ZONE-fire wbdbo 90"
        assert sources["Finish_WF04_Paint"]["suggested_target"] == "42 INNER WALL FINISH-WF04"
        assert sources["ZZZ_MYSTERY_LAYER"]["suggested_target"] == "__skip__"

        # 2. Reserved layer guard on run
        r_res = tc.post(
            "/api/clean-drawing/run",
            json={"mapping": {"A-WALL-METALSTUD": "22 INNER WALL-metalstud"}, "layers": ["00 Existing Situation"]},
        )
        assert r_res.status_code == 400
        assert r_res.json()["error"]["code"] == "reserved_layer"

        # 3. Dry-run preview (default dry_run=True -> no setup_class, wrap_undo=False)
        seen_commands.clear()
        r_dry = tc.post(
            "/api/clean-drawing/run",
            json={
                "mapping": {
                    "A-WALL-METALSTUD": "22 INNER WALL-metalstud",
                    "ZZZ_MYSTERY_LAYER": "__skip__",
                },
                "ensure_standard_classes": True,
                "enforce_by_class": True,
            },
        )
        assert r_dry.status_code == 200
        dry = r_dry.json()
        assert dry["ok"] is True
        assert dry["dry_run"] is True
        assert dry["mapped_count"] == 1
        assert dry["classes_created"] == []
        assert [c[0] for c in seen_commands] == ["reclass", "class_style"]
        assert all(c[2] is False for c in seen_commands)  # wrap_undo=False on dry_run

        # 4. Real apply (dry_run=False -> setup_class + reclass + class_style with wrap_undo=True)
        seen_commands.clear()
        r_app = tc.post(
            "/api/clean-drawing/run",
            json={
                "mapping": {
                    "A-WALL-METALSTUD": "22 INNER WALL-metalstud",
                    "72 MILLWORK-new": "72 MILLWORK-new furniture",
                },
                "dry_run": False,
                "ensure_standard_classes": True,
                "enforce_by_class": True,
            },
        )
        assert r_app.status_code == 200
        app_res = r_app.json()
        assert app_res["ok"] is True
        assert app_res["dry_run"] is False
        assert app_res["mapped_count"] == 2
        assert len(app_res["classes_created"]) == 2
        assert [c[0] for c in seen_commands] == ["setup_class", "setup_class", "reclass", "class_style"]
        assert all(c[2] is True for c in seen_commands)  # wrap_undo=True on real run


def test_every_ddock_suggestion_rule_targets_canonical_class():
    from vectorworks_mcp import standards as S
    from vectorworks_mcp import web_ui as W

    for _pat, target, _reason in W._NL_SFB_PREFIX_RULES:
        assert target in S.DDOCK_CLASS_SET, f"Prefix rule target not in DDOCK_CLASS_SET: {target!r}"
    for _kws, target, _reason in W._KEYWORD_RULES:
        assert target in S.DDOCK_CLASS_SET, f"Keyword rule target not in DDOCK_CLASS_SET: {target!r}"

    # Spot-check key user-specified studio mappings
    expected = {
        "Brandwering": "09 ZONE-fire wbdbo 60",
        "Ruimte_Area": "09 ZONE-space",
        "Trap_BG": "24 STAIRS-stairs",
        "Dak_Constructie": "27 ROOFS-roof",
        "Deuren_Binnen": "32 INNER WALL OPENING-inner wall opening",
        "Kozijn_Gevel": "31 EXTERNAL WALL OPENING-external wall opening",
        "Sprinkler_Leiding": "50 W INSTALLATIONS-sprinkler",
        "Data_UTP": "60 E INSTALLATIONS-data",
        "Elektra_WCD": "60 E INSTALLATIONS-e installation",
        "Verlichting_Plafond": "63 LIGHTING-ceiling",
        "Beveiliging_Camera": "65 SECURITY-ceiling",
        "Lift_Kern": "66 TRANSPORT INSTALLATIONS-elevator",
        "Keuken_Pantry": "73 KITCHEN AMENITIES-kitchen",
        "Toilet_WC": "74 SANITARY AMENITIES-sanitary",
        "Balie_Maatwerk": "72 MILLWORK-new furniture",
        "Gordijn_Rail": "80 CURTAIN-text and dimentions",
        "Meubilair_Stoel": "82 STANDARD FURNITURE-new furniture",
        "Groen_Planten": "90 TERRAIN-indoor plants & trees",
        "Sloop_Wanden": "08 BK GENERIC-demolition work",
        "Bestaand_Casco": "08 BK GENERIC-existing situation",
        "Glaswand_Kantoor": "22 INNER WALL-system wall glass",
        "Stramien_Grid": "00 BASIS-gridlines",
        "Maatvoering_Text": "00 BASIS-text & dimensions",
        "FL07_Tile": "43 FLOOR FINISH-FL07",
        "CF03_Acoustic": "45 CEILING FINISH-CF03",
    }
    for src, want in expected.items():
        got, _conf, _reason = W._suggest_ddock_target(src)
        assert got == want, f"For {src!r}, expected {want!r}, got {got!r}"


def test_stats_api_endpoints_and_snapshot_history(wired_mock_bridge):
    _srv, state = wired_mock_bridge
    raw_stats = {
        "doc": {
            "file": "StudioA.vwx",
            "file_path": "/tmp/StudioA.vwx",
            "file_size_bytes": 4_200_000,
            "units": {"unit_to_m": 0.001, "length_mark": "mm"},
            "timestamp": 1764694800.0,
            "design_layers": [{"name": "01 Plan", "visibility": "visible"}],
            "sheet_layers": [{"name": "A-101", "visibility": "visible"}],
        },
        "spaces": [
            {
                "uuid": "s1",
                "name": "Atelier",
                "number": "01",
                "level": "01 Plan",
                "area_m2": 80.0,
                "perimeter_m": 36.0,
                "ceiling_height_m": 3.0,
                "volume_m3": 240.0,
                "function": "Office",
                "source_type": "Space PIO",
            }
        ],
        "ffe": [
            {
                "uuid": "f1",
                "name": "Desk Chair",
                "class": "82-1_LooseFurniture_Seating",
                "layer": "01 Plan",
                "seat_type": "assigned",
                "seat_count": 4,
                "product_id": "DC-1",
            }
        ],
        "ffe_total_count": 1,
        "ffe_truncated": False,
        "partitions_openings_finishes": {"walls": [], "doors": [], "windows": [], "slabs_finishes": []},
        "mep_lighting": {"lighting": [], "power_data": []},
        "health": {
            "total_objects": 10,
            "by_dimension": {"2d": 4, "3d": 4, "hybrid_symbol": 2, "annotation_text_dim": 0, "other": 0},
            "default_class_objects": 0,
            "total_classes": 5,
            "non_standard_classes": [],
            "defined_symbols_count": 2,
            "used_symbols_count": 1,
            "unused_symbols": ["Unused1"],
            "unused_symbols_total": 1,
            "objects_with_records": 2,
            "objects_with_product_id": 1,
            "objects_with_finish": 1,
        },
    }

    def handler(req):
        if req.get("method") == "run_command" and (req.get("params") or {}).get("command") == "drawing_stats":
            return {"ok": True, "result": raw_stats}
        return {"ok": True, "result": {}}

    state["handler"] = handler

    with panel_client() as tc:
        # Invalid standard -> 400
        r_bad = tc.post("/api/stats", json={"area_standard": "BAD_STD"})
        assert r_bad.status_code == 400

        # POST /api/stats (no snapshot saved)
        r1 = tc.post("/api/stats", json={"area_standard": "NEN 2580", "planned_fte": 10})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["ok"] is True
        assert d1["headline"]["nua_m2"]["value"] == 80.0
        assert d1["headline"]["total_seats"]["value"] == 4
        assert d1["sections"]["version_delta"]["history_count"] == 0

        # POST /api/stats/snapshot (saves snapshot #1)
        r2 = tc.post("/api/stats/snapshot", json={"area_standard": "BOMA", "label": "Baseline v1"})
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["ok"] is True
        assert d2["sections"]["version_delta"]["saved_snapshot"]["label"] == "Baseline v1"
        assert d2["sections"]["version_delta"]["history_count"] == 1

        # GET /api/stats/history?doc_name=StudioA.vwx
        r3 = tc.get("/api/stats/history", params={"doc_name": "StudioA.vwx"})
        assert r3.status_code == 200
        d3 = r3.json()
        assert d3["ok"] is True
        assert d3["count"] == 1
        assert d3["snapshots"][0]["label"] == "Baseline v1"


def test_publish_sheets_rejects_missing_or_zero_byte_pdf(wired_mock_bridge, tmp_path):
    _srv, state = wired_mock_bridge

    def handler(req):
        if req.get("method") == "export_pdf":
            params = req.get("params") or {}
            from pathlib import Path

            p = Path(params["path"])
            if "Zero" in p.name:
                p.write_bytes(b"")  # 0-byte file
            # For "Missing", intentionally write nothing!
            return {"ok": True, "result": {"path": str(p), "exists": False, "size_bytes": 0}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    out_dir = tmp_path / "pub_fail"

    with panel_client() as tc:
        r = tc.post(
            "/api/publish-sheets",
            json={
                "sheets": ["A-101 Missing", "A-102 Zero"],
                "output_dir": str(out_dir),
                "update_viewports": False,
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is False
        assert data["succeeded"] == 0
        assert data["failed"] == 2
        assert all(item["ok"] is False for item in data["published"])
        assert all(item["error"] for item in data["published"])


def test_publish_sheets_surfaces_v320_restart_hint_on_unknown_method(wired_mock_bridge, tmp_path):
    _srv, state = wired_mock_bridge

    def handler(req):
        if req.get("method") == "export_pdf":
            return {"ok": False, "error": {"code": "unknown_method", "message": "Unknown method: export_pdf"}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    with panel_client() as tc:
        r = tc.post(
            "/api/publish-sheets",
            json={"sheets": ["A-101"], "output_dir": str(tmp_path / "out"), "update_viewports": False},
        )
        assert r.status_code == 200
        d = r.json()
        assert d["ok"] is False
        assert "Restart Vectorworks 2026" in d["published"][0]["error"]
        assert "v3.2.0" in d["published"][0]["error"]


def test_rfi_export_valid_png_markdown_and_guards(tmp_path):
    from pathlib import Path

    fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 24
    valid_b64 = base64.b64encode(fake_png).decode("ascii")
    out_dir = tmp_path / "rfis"

    with panel_client() as tc:
        # 1. Non-PNG payload rejected with 400
        bad_b64 = base64.b64encode(b"NOT_A_PNG_FILE").decode("ascii")
        r_bad = tc.post(
            "/api/rfi/export",
            json={"png_base64": bad_b64, "rfi_id": "RFI-001", "output_dir": str(out_dir)},
        )
        assert r_bad.status_code == 400
        assert r_bad.json()["ok"] is False

        # 2. Invalid base64 rejected with 400
        r_b64 = tc.post(
            "/api/rfi/export",
            json={"png_base64": "!!!not-base64!!!", "rfi_id": "RFI-001", "output_dir": str(out_dir)},
        )
        assert r_b64.status_code == 400

        # 3. Valid PNG + companion .md + path traversal sanitization in rfi_id & title
        r_ok = tc.post(
            "/api/rfi/export",
            json={
                "png_base64": "data:image/png;base64," + valid_b64,
                "rfi_id": "../RFI/001",
                "title": "Ceiling: clearance / grid A",
                "note": "Check duct clearance above acoustic baffle.",
                "output_dir": str(out_dir),
                "doc_name": "HQ_Floor3.vwx",
                "active_layer": "01 Plan",
                "view": "Right Iso",
                "render_mode": "Shaded",
                "save_markdown": True,
            },
        )
        assert r_ok.status_code == 200
        res = r_ok.json()
        assert res["ok"] is True
        assert res["png_size_bytes"] == len(fake_png)
        png_p = Path(res["png_path"])
        md_p = Path(res["md_path"])
        assert png_p.parent == out_dir.resolve()
        assert md_p.parent == out_dir.resolve()
        assert png_p.read_bytes() == fake_png
        assert ".." not in png_p.name and "/" not in png_p.name and ":" not in png_p.name
        md_txt = md_p.read_text(encoding="utf-8")
        assert "Check duct clearance above acoustic baffle." in md_txt
        assert f"![{res['rfi_id']}]({png_p.name})" in md_txt
        assert "HQ_Floor3.vwx" in md_txt

        # 4. save_markdown=False omits companion .md
        r_nomd = tc.post(
            "/api/rfi/export",
            json={
                "png_base64": valid_b64,
                "rfi_id": "RFI-002",
                "output_dir": str(out_dir),
                "save_markdown": False,
            },
        )
        assert r_nomd.status_code == 200
        assert r_nomd.json()["ok"] is True
        assert r_nomd.json()["md_path"] is None




# ------------------------------------------------------------------ Request guard (cross-site protection)


def test_each_launch_gets_a_fresh_random_token():
    a, b = create_web_app(), create_web_app()
    assert a.state.panel_token != b.state.panel_token
    assert len(a.state.panel_token) >= 32


def test_api_rejects_missing_or_wrong_token():
    with panel_client(token=None) as tc:
        resp = tc.post("/api/python", json={"code": "print(1)"})
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "forbidden"
        assert tc.get("/api/status").status_code == 403
    with panel_client(token="wrong") as tc:
        assert tc.post("/api/python", json={"code": "print(1)"}).status_code == 403


def test_api_rejects_cross_site_simple_post():
    """A malicious page's no-cors `text/plain` POST must never reach Vectorworks."""
    with panel_client() as tc:
        resp = tc.post(
            "/api/python",
            content='{"code": "import os"}',
            headers={"Content-Type": "text/plain", "Origin": "https://evil.example"},
        )
        assert resp.status_code == 403


def test_api_rejects_non_json_content_type_even_with_token():
    with panel_client() as tc:
        resp = tc.post("/api/python", content='{"code": "x"}', headers={"Content-Type": "text/plain"})
        assert resp.status_code == 403
        assert "application/json" in resp.json()["error"]["message"]


def test_rejects_foreign_host_header_dns_rebinding():
    with panel_client() as tc:
        assert tc.get("/", headers={"Host": "attacker.example:8766"}).status_code == 403
        assert tc.get("/api/status", headers={"Host": "attacker.example:8766"}).status_code == 403


def test_same_origin_request_from_panel_page_is_allowed():
    with panel_client(headers={"Origin": PANEL_BASE_URL}) as tc:
        assert tc.get("/").status_code == 200
        resp = tc.post("/api/python", json={})
        # Passes the guard and reaches the route's own validation.
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "invalid_params"


def test_localhost_hostname_is_allowed():
    app = create_web_app(token=TEST_TOKEN)
    with TestClient(app, base_url="http://localhost:8766", headers={"X-VW-Panel-Token": TEST_TOKEN}) as tc:
        assert tc.get("/").status_code == 200
        assert tc.post("/api/python", json={}).status_code == 400


# ------------------------------------------------------------------ Create Sheets & Control Panel improvements


def test_panel_html_includes_create_sheets_and_improvements():
    with panel_client() as tc:
        html = tc.get("/").text
        assert "createSheetsCard" in html
        assert "btnCreateSheets" in html
        assert "csTitleBlock" in html
        assert "existingSheetsCard" in html
        assert "btnEsFixDpi" in html
        assert "btnEsExportXlsx" in html
        assert "btnEsExportCsv" in html
        assert "vcActiveLayer" in html
        assert "vcSavedViews" in html
        assert "sheetViewportsCard" in html
        assert "vlSheet" in html
        assert "vlTableBody" in html
        assert "sec-schedules" in html
        assert "cadExportCard" in html
        assert "pubSearch" in html
        assert "pubSetSel" in html
        assert "cleanFilter" in html
        assert "hlTrendCard" in html
        assert "btnEsAddTbb" in html
        assert "rfiMarkupBar" in html
        assert "btnPublishDwgs" in html
        assert "tbbDataCard" in html
        assert "findReplaceCard" in html
        assert "pySnippetSel" in html
        assert "btnAuditCopy" in html
        assert "btnCsTplXlsx" in html
        assert "btnCsTplCsv" in html
        assert "cvDesignLayers" in html
        assert "btnUndo" in html
        assert "btnRedo" in html
        # Starter viewport must be OFF by default and Skip existing must be active default
        assert '<input type="checkbox" id="csCreateVp">' in html
        assert '<button class="active" data-exists="skip">Skip existing</button>' in html
        # RFI markups must stay intact when saving (never wiped by Capture & Save RFI)
        assert "shouldRecapture = captureFresh && !hasMarkups" in html
        assert "Save Marked-Up RFI (" in html
        assert "lostpointercapture" in html
        # Statistics must not auto-load on boot
        assert "loadStatus().then(() => loadStats" not in html


def test_undo_and_redo_endpoints(wired_mock_bridge):
    _srv, state = wired_mock_bridge
    doc_open = {"name": "Studio.vwx"}
    menu_calls: list[str] = []

    def handler(req):
        method = req.get("method")
        params = req.get("params") or {}
        if method == "host_info":
            return {"ok": True, "result": {"doc_name": doc_open["name"]}}
        if method == "do_menu":
            menu_calls.append(params.get("name"))
            return {"ok": True, "result": {"invoked": params.get("name")}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    with panel_client() as tc:
        r_u = tc.post("/api/undo", json={"steps": 2})
        assert r_u.status_code == 200
        assert r_u.json()["ok"] is True
        assert r_u.json()["steps_done"] == 2
        assert menu_calls == ["Undo", "Undo"]

        r_r = tc.post("/api/redo", json={})
        assert r_r.status_code == 200
        assert r_r.json()["action"] == "redo"
        assert menu_calls[-1] == "Redo"

        # Invalid steps rejected
        assert tc.post("/api/undo", json={"steps": 0}).status_code == 400
        assert tc.post("/api/undo", json={"steps": 25}).status_code == 400

        # No open document -> no_document
        doc_open["name"] = ""
        r_nd = tc.post("/api/undo", json={"steps": 1})
        assert r_nd.status_code == 200
        assert r_nd.json()["ok"] is False
        assert r_nd.json()["error"]["code"] == "no_document"


def test_sheets_parse_template_and_create_endpoints(wired_mock_bridge, monkeypatch):
    import sys

    _srv, state = wired_mock_bridge
    seen: list[tuple[str, dict]] = []

    def handler(req):
        if req.get("method") == "run_command":
            p = req.get("params") or {}
            seen.append((p.get("command"), p.get("args") or {}))
            return {
                "ok": True,
                "result": {
                    "created": len((p.get("args") or {}).get("sheets") or []),
                    "updated": 0,
                    "skipped": 0,
                    "failed": 0,
                    "sheets": [],
                },
            }
        return {"ok": True, "result": {}}

    state["handler"] = handler

    with panel_client() as tc:
        # 1. CSV template works without openpyxl
        monkeypatch.setitem(sys.modules, "openpyxl", None)
        r_csv = tc.get("/api/sheets/template", params={"format": "csv"})
        assert r_csv.status_code == 200
        assert r_csv.text.splitlines()[0] == "Drawing Code,Drawing Name,Page Size,Orientation,Scale,DPI"

        # 2. XLSX template and upload show clear 'pip install openpyxl' message when openpyxl missing
        r_xlsx_tpl = tc.get("/api/sheets/template", params={"format": "xlsx"})
        assert r_xlsx_tpl.status_code == 400
        assert "pip install openpyxl" in r_xlsx_tpl.json()["error"]["message"]

        r_xlsx_up = tc.post(
            "/api/sheets/parse",
            json={"filename": "list.xlsx", "content_base64": base64.b64encode(b"PK\x03\x04").decode("ascii")},
        )
        assert r_xlsx_up.status_code == 400
        assert r_xlsx_up.json()["error"]["code"] == "missing_dependency"
        assert "pip install openpyxl" in r_xlsx_up.json()["error"]["message"]

        # 3. CSV upload parses Dutch headers cleanly without openpyxl
        dutch_csv = "Tekeningnummer;Titel;Formaat;Schaal\nA-101;Plattegrond;A1;1:50\n".encode("utf-8")
        r_parse = tc.post(
            "/api/sheets/parse",
            json={"filename": "lijst.csv", "content_base64": base64.b64encode(dutch_csv).decode("ascii")},
        )
        assert r_parse.status_code == 200
        pd = r_parse.json()
        assert pd["ok"] is True
        assert pd["rows"][0]["code"] == "A-101"
        assert pd["rows"][0]["name"] == "Plattegrond"
        assert pd["rows"][0]["page_size"] == "A1"
        assert pd["rows"][0]["scale"] == 50.0

        # 4. Reserved layer guard on /api/sheets/create
        r_res = tc.post(
            "/api/sheets/create",
            json={"sheets": [{"code": "00 Existing Situation", "name": "Bad", "page_size": "A1"}]},
        )
        assert r_res.status_code == 400
        assert r_res.json()["error"]["code"] == "reserved_layer"

        # 5. Valid /api/sheets/create forwards defaults (if_exists=skip, create_viewport=False)
        r_cr = tc.post(
            "/api/sheets/create",
            json={
                "sheets": [
                    {"code": "A-101", "name": "Floor Plan", "page_size": "A1", "orientation": "landscape", "scale": "1:50", "dpi": 300}
                ]
            },
        )
        assert r_cr.status_code == 200
        assert r_cr.json()["ok"] is True
        assert seen[-1][0] == "create_sheets"
        assert seen[-1][1]["if_exists"] == "skip"
        assert seen[-1][1]["create_viewport"] is False
        assert seen[-1][1]["sheets"][0]["scale"] == 50.0

        # 6. Exact title_block_style (with trailing space) preserved through /api/sheets/create
        r_tbb = tc.post(
            "/api/sheets/create",
            json={
                "sheets": [{"code": "A-102", "name": "RCP", "page_size": "A1"}],
                "title_block_style": "DDOCK TITLE BLOCK ",
            },
        )
        assert r_tbb.status_code == 200
        assert seen[-1][1]["title_block_style"] == "DDOCK TITLE BLOCK "


def test_drawing_register_and_layer_show_endpoints(wired_mock_bridge, monkeypatch):
    import sys

    _srv, state = wired_mock_bridge
    seen: list[tuple[str, dict]] = []

    def handler(req):
        method = req.get("method")
        p = req.get("params") or {}
        if method == "host_info":
            return {"ok": True, "result": {"doc_name": "HQ Project.vwx"}}
        if method == "run_command":
            cmd = p.get("command")
            args = p.get("args") or {}
            seen.append((cmd, args))
            if cmd == "list_layers":
                return {
                    "ok": True,
                    "result": {
                        "active_layer": "01 Plan",
                        "layers": [
                            {"name": "01 Plan", "layer_type": "design"},
                            {
                                "name": "00-ES",
                                "layer_type": "sheet",
                                "sheet_title": "Existing Situation",
                                "page_size": "A1",
                                "orientation": "landscape",
                                "page_width_mm": 841.0,
                                "page_height_mm": 594.0,
                                "dpi": 300,
                                "viewport_count": 2,
                                "has_title_block": True,
                                "title_block_style": "DDOCK TITLE BLOCK ",
                            },
                        ],
                    },
                }
            return {"ok": True, "result": {"layer": args.get("layer")}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    with panel_client() as tc:
        # CSV register works without openpyxl
        monkeypatch.setitem(sys.modules, "openpyxl", None)
        r_csv = tc.get("/api/sheets/register", params={"format": "csv"})
        assert r_csv.status_code == 200
        assert 'filename="HQ Project_drawing_register.csv"' in r_csv.headers["content-disposition"]
        lines = r_csv.text.splitlines()
        assert lines[0].startswith("Drawing Code,Drawing Name,Page Size")
        assert "00-ES,Existing Situation,A1,Landscape,841.0,594.0,300,2,DDOCK TITLE BLOCK" in lines[1]

        # XLSX register shows clear pip install openpyxl message when missing
        r_xlsx = tc.get("/api/sheets/register", params={"format": "xlsx"})
        assert r_xlsx.status_code == 400
        assert "pip install openpyxl" in r_xlsx.json()["error"]["message"]

        # POST /api/layer/show switches Vectorworks to the sheet
        r_show = tc.post("/api/layer/show", json={"layer": "00-ES"})
        assert r_show.status_code == 200
        assert r_show.json()["ok"] is True
        assert seen[-1] == ("show_layer", {"layer": "00-ES", "select_all": False, "fit": True})


def test_saved_view_and_viewports_inspector_endpoints(wired_mock_bridge):
    _srv, state = wired_mock_bridge
    calls: list[tuple[str, dict]] = []

    def handler(req):
        method = req.get("method")
        p = req.get("params") or {}
        calls.append((method, p))
        if method == "restore_saved_view":
            return {"ok": True, "result": {"restored": p.get("name")}}
        if method == "run_command":
            cmd = p.get("command")
            args = p.get("args") or {}
            if cmd == "vp_list":
                return {
                    "ok": True,
                    "result": {
                        "layer": args.get("layer"),
                        "viewports": [
                            {
                                "uuid": "vp-1",
                                "name": "Viewport-1",
                                "scale": 50.0,
                                "view": "top_plan",
                                "render_mode": "shaded",
                                "out_of_date": True,
                                "drawing_number": "01",
                                "drawing_title": "Floor Plan",
                            }
                        ],
                    },
                }
            if cmd == "select_objects":
                return {"ok": True, "result": {"selected": len(args.get("uuids") or [])}}
            return {"ok": True, "result": {"layer": args.get("layer")}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    with panel_client() as tc:
        assert tc.post("/api/saved-view", json={"name": ""}).status_code == 400
        r_sv = tc.post("/api/saved-view", json={"name": "Ground Floor ISO"})
        assert r_sv.status_code == 200
        assert r_sv.json()["restored"] == "Ground Floor ISO"

        assert tc.post("/api/viewports/list", json={}).status_code == 400
        r_vl = tc.post("/api/viewports/list", json={"layer": "00-WFP"})
        assert r_vl.status_code == 200
        vps = r_vl.json()["viewports"]
        assert len(vps) == 1
        assert vps[0]["out_of_date"] is True
        assert vps[0]["render_mode"] == "shaded"

        assert tc.post("/api/viewports/focus", json={}).status_code == 400
        r_fc = tc.post("/api/viewports/focus", json={"layer": "00-WFP", "uuid": "vp-1"})
        assert r_fc.status_code == 200
        assert r_fc.json()["selected"] == 1
        assert [c[0] for c in calls[-3:]] == ["run_command", "run_command", "do_menu"]


def test_schedules_explorer_and_cad_export_endpoints(wired_mock_bridge, tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    _srv, state = wired_mock_bridge
    seen: list[tuple[str, dict]] = []

    def handler(req):
        method = req.get("method")
        p = req.get("params") or {}
        seen.append((method, p))
        if method == "host_info":
            return {"ok": True, "result": {"doc_name": "Studio HQ.vwx"}}
        if method == "export_dwg":
            Path(p["path"]).write_bytes(b"AC1032" + b"\x00" * 64)
            return {"ok": True, "result": {"path": p["path"]}}
        if method == "export_ifc":
            Path(p["path"]).write_bytes(b"ISO-10303-21;\nEND-ISO-10303-21;\n")
            return {"ok": True, "result": {"schema": "IFC4"}}
        if method == "run_command":
            cmd = p.get("command")
            args = p.get("args") or {}
            if cmd == "list_spaces":
                return {"ok": True, "result": {"count": 1, "spaces": [{"number": "101", "name": "Office", "area_m2": 42.5, "uuid": "sp-1"}]}}
            if cmd == "list_openings":
                return {"ok": True, "result": {"count": 1, "openings": [{"id": "D01", "kind": "door", "width": 1000.0, "height": 2200.0, "uuid": "op-1"}]}}
            if cmd == "list_worksheets":
                return {"ok": True, "result": {"count": 1, "worksheets": [{"name": "Room Schedule", "rows": 5, "cols": 3}]}}
            if cmd == "read_worksheet":
                return {"ok": True, "result": {"name": args.get("name"), "rows": 2, "cols": 2, "table": []}}
            if cmd == "export_3d":
                Path(args["path"]).write_bytes(b"STEP-DATA")
                return {"ok": True, "result": {"path": args["path"]}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    out_dir = tmp_path / "cad_out"

    with panel_client() as tc:
        # 1. Schedules load (spaces, openings, worksheets, worksheet)
        assert tc.post("/api/schedules/load", json={"kind": "spaces"}).json()["spaces"][0]["name"] == "Office"
        assert tc.post("/api/schedules/load", json={"kind": "openings"}).json()["openings"][0]["id"] == "D01"
        assert tc.post("/api/schedules/load", json={"kind": "worksheets"}).json()["worksheets"][0]["name"] == "Room Schedule"
        assert tc.post("/api/schedules/load", json={"kind": "worksheet", "name": "Room Schedule"}).json()["name"] == "Room Schedule"
        assert tc.post("/api/schedules/load", json={"kind": "worksheet", "name": ""}).status_code == 400
        assert tc.post("/api/schedules/load", json={"kind": "invalid"}).status_code == 400

        # 2. Schedule export CSV works without openpyxl; XLSX errors cleanly when missing
        monkeypatch.setitem(sys.modules, "openpyxl", None)
        r_csv = tc.post(
            "/api/schedules/export",
            json={"format": "csv", "filename_stem": "rooms", "columns": ["No", "Name"], "rows": [["101", "Office"]]},
        )
        assert r_csv.status_code == 200
        assert r_csv.text.splitlines() == ["No,Name", "101,Office"]

        r_xlsx = tc.post(
            "/api/schedules/export",
            json={"format": "xlsx", "filename_stem": "rooms", "columns": ["No", "Name"], "rows": [["101", "Office"]]},
        )
        assert r_xlsx.status_code == 400
        assert "pip install openpyxl" in r_xlsx.json()["error"]["message"]

        # 3. Dialog-free CAD / BIM / 3D exports
        r_dwg = tc.post("/api/export/cad", json={"format": "dwg", "version": "2018", "layer": "00-ES", "output_dir": str(out_dir)})
        assert r_dwg.status_code == 200
        assert r_dwg.json()["ok"] is True
        assert r_dwg.json()["filename"] == "Studio HQ_00-ES.dwg"
        assert r_dwg.json()["size_bytes"] > 0

        r_ifc = tc.post("/api/export/cad", json={"format": "ifc", "output_dir": str(out_dir)})
        assert r_ifc.status_code == 200
        assert r_ifc.json()["filename"] == "Studio HQ.ifc"

        r_step = tc.post("/api/export/cad", json={"format": "step", "filename": "Model3D", "output_dir": str(out_dir)})
        assert r_step.status_code == 200
        assert r_step.json()["filename"] == "Model3D.step"

        assert tc.post("/api/export/cad", json={"format": "exe", "output_dir": str(out_dir)}).status_code == 400
        assert tc.post("/api/export/cad", json={"format": "dwg", "version": "9999", "output_dir": str(out_dir)}).status_code == 400


def test_title_blocks_batch_dwg_schedule_edits_and_replace_text(wired_mock_bridge, tmp_path):
    from pathlib import Path

    _srv, state = wired_mock_bridge
    seen: list[tuple[str, dict]] = []

    def handler(req):
        method = req.get("method")
        p = req.get("params") or {}
        seen.append((method, p))
        if method == "host_info":
            return {"ok": True, "result": {"doc_name": "Project.vwx"}}
        if method == "export_dwg":
            Path(p["path"]).write_bytes(b"AC1032" + b"\x00" * 40)
            return {"ok": True, "result": {"path": p["path"]}}
        if method == "edit_openings":
            return {"ok": True, "result": {"edited": 1, "replaced": {}}}
        if method == "run_command":
            cmd = p.get("command")
            args = p.get("args") or {}
            if cmd == "get_title_block_data":
                return {"ok": True, "result": {"sheet_total": 2, "sheets_with_tbb": 2, "project_data": {"Project Name": "HQ"}, "sheet_data_common": {"Status": "FD"}, "mixed_fields": []}}
            if cmd == "update_title_block_data":
                return {"ok": True, "result": {"updated": 2, "sheets": ["A-101", "A-102"]}}
            if cmd == "set_space_fields":
                return {"ok": True, "result": {"count": 1, "spaces": [{"uuid": args["uuids"][0]}]}}
            if cmd == "replace_text":
                return {"ok": True, "result": {"changed": 3, "texts_scanned": 20, "dry_run": args.get("dry_run")}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    dwg_dir = tmp_path / "dwgs"

    with panel_client() as tc:
        # 1. Batch Title Blocks
        r_g = tc.get("/api/title-blocks/get")
        assert r_g.status_code == 200
        assert r_g.json()["project_data"]["Project Name"] == "HQ"

        assert tc.post("/api/title-blocks/update", json={}).status_code == 400
        r_u = tc.post("/api/title-blocks/update", json={"project_data": {"Project Name": "New HQ"}, "sheet_data": {"Status": "DO"}})
        assert r_u.status_code == 200
        assert r_u.json()["updated"] == 2

        # 2. Batch DWG export
        r_dwgs = tc.post("/api/publish-dwgs", json={"sheets": ["A-101", "A-102"], "output_dir": str(dwg_dir), "prefix_doc": True})
        assert r_dwgs.status_code == 200
        d = r_dwgs.json()
        assert d["ok"] is True
        assert d["succeeded"] == 2
        assert d["published"][0]["filename"] == "Project_A-101.dwg"

        # 3. Schedule inline edits (Space & Opening)
        r_sp = tc.post("/api/schedules/edit-space", json={"uuid": "sp-1", "number": "102", "name": "Boardroom"})
        assert r_sp.status_code == 200
        assert r_sp.json()["count"] == 1

        r_op = tc.post("/api/schedules/edit-opening", json={"uuid": "op-1", "id_label": "D02", "width": 1000, "height": 2300})
        assert r_op.status_code == 200
        assert r_op.json()["edited"] == 1
        assert tc.post("/api/schedules/edit-opening", json={"uuid": "op-1", "width": -5}).status_code == 400

        # 4. Find & Replace Text (default dry_run=True + reserved layer guard)
        assert tc.post("/api/replace-text", json={"find": "foo", "layer": "00 Existing Situation"}).status_code == 400
        r_rt = tc.post("/api/replace-text", json={"find": "Old", "replace": "New"})
        assert r_rt.status_code == 200
        assert r_rt.json()["dry_run"] is True
        assert r_rt.json()["changed"] == 3


def test_auto_reload_retries_once_on_unknown_runtime_command(wired_mock_bridge):
    _srv, state = wired_mock_bridge
    attempts: list[dict] = []

    def handler(req):
        if req.get("method") == "run_command":
            args = (req.get("params") or {}).get("args") or {}
            attempts.append(dict(args))
            if not args.get("_reload"):
                return {
                    "ok": False,
                    "error": {"code": "invalid_params", "message": "unknown vw_runtime command: 'get_title_block_data'"},
                }
            return {"ok": True, "result": {"sheet_total": 1, "sheets_with_tbb": 1, "project_data": {}, "sheet_data_common": {}, "mixed_fields": []}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    with panel_client() as tc:
        r = tc.get("/api/title-blocks/get")
        assert r.status_code == 200
        assert r.json()["ok"] is True
        assert len(attempts) == 2
        assert attempts[1].get("_reload") is True


def test_drawing_auto_dimension_and_ffe_schedule_endpoints(wired_mock_bridge):
    import io
    import openpyxl

    _srv, state = wired_mock_bridge
    calls: list[tuple[str, dict]] = []

    sample_ffe = {
        "total_instances": 10,
        "unique_types": 2,
        "categories_count": 2,
        "rooms_detected": 2,
        "layers_scanned": ["00-Furniture Plan", "00-Builders plan"],
        "schedule": [
            {
                "code": "FFE-001",
                "category": "Loose Furniture",
                "item_name": "Guestroom Bed",
                "description": "King bed",
                "rooms": "101.1 GUESTROOM",
                "layer": "00-Furniture Plan",
                "class": "82 STANDARD FURNITURE-new furniture",
                "width_mm": 2000,
                "depth_mm": 1800,
                "height_mm": 550,
                "qty": 4,
                "manufacturer": "Studio Co",
                "model": "K-200",
                "finish": "Oak",
                "supplier": "Direct",
                "unit_cost": 1250.0,
                "total_cost": 5000.0,
                "notes": "",
                "source_kind": "symbol",
                "uuids": ["u1", "u2", "u3", "u4"],
            },
            {
                "code": "FFE-002",
                "category": "Sanitary & Plumbing",
                "item_name": "WC Wall Hung",
                "description": "",
                "rooms": "101.2 WATER CLOSET",
                "layer": "00-Builders plan",
                "class": "74 SANITARY AMENITIES-sanitary",
                "width_mm": 540,
                "depth_mm": 360,
                "height_mm": 400,
                "qty": 6,
                "manufacturer": "Duravit",
                "model": "ME",
                "finish": "White ceramic",
                "supplier": "",
                "unit_cost": None,
                "total_cost": None,
                "notes": "",
                "source_kind": "symbol",
                "uuids": ["w1", "w2", "w3", "w4", "w5", "w6"],
            },
        ],
        "by_category": [
            {"category": "Sanitary & Plumbing", "unique_types": 1, "total_qty": 6, "total_cost": 0.0},
            {"category": "Loose Furniture", "unique_types": 1, "total_qty": 4, "total_cost": 5000.0},
        ],
        "by_room": [
            {"room": "101.1 GUESTROOM", "layer": "00-Furniture Plan", "code": "FFE-001", "category": "Loose Furniture", "item_name": "Guestroom Bed", "dimensions": "2000x1800x550", "qty": 4},
            {"room": "101.2 WATER CLOSET", "layer": "00-Builders plan", "code": "FFE-002", "category": "Sanitary & Plumbing", "item_name": "WC Wall Hung", "dimensions": "540x360x400", "qty": 6},
        ],
        "instances": [],
    }

    def handler(req):
        if req.get("method") == "run_command":
            p = req.get("params") or {}
            cmd = p.get("command")
            args = p.get("args") or {}
            calls.append((cmd, args))
            if cmd == "list_dim_standards":
                return {
                    "ok": True,
                    "result": {
                        "active_standard": "D/DOCK",
                        "standards": [{"name": "D/DOCK", "index": -1, "custom": True, "active": True, "used_count": 7}, {"name": "Arch", "index": 1, "custom": False, "active": False, "used_count": 0}],
                        "dim_classes": ["00 BASIS-text & dimensions", "Dimension"],
                        "viewports": [{"sheet": "00-WFP", "name": "Viewport-1", "uuid": "vp-1", "drawing_number": "01", "drawing_title": "Floor Plan", "scale": 50.0, "existing_dims": 0}],
                        "design_layers": [{"name": "00-Builders plan", "scale": 50.0, "object_count": 60, "wall_count": 27, "existing_dims": 5, "reserved": False}],
                    },
                }
            if cmd == "auto_dimension":
                return {
                    "ok": True,
                    "result": {
                        "mode": args.get("mode"),
                        "detail_level": args.get("detail_level"),
                        "dim_standard": "D/DOCK",
                        "dim_class": "00 BASIS-text & dimensions",
                        "centered_text": True,
                        "dry_run": bool(args.get("dry_run")),
                        "targets": [{"target": "00-WFP / Viewport-1", "scale": 50.0, "planned": 8, "created": 0 if args.get("dry_run") else 8, "by_category": {"overall": 2, "wall_chain": 6}}],
                        "total_planned": 8,
                        "total_created": 0 if args.get("dry_run") else 8,
                        "total_cleared": 0,
                        "total_errors": 0,
                    },
                }
            if cmd == "ffe_schedule":
                return {"ok": True, "result": sample_ffe}
            if cmd == "create_worksheet":
                return {"ok": True, "result": {"name": args.get("name") or "FF&E Schedule"}}
            if cmd == "set_worksheet_cells":
                return {"ok": True, "result": {"written": len(args.get("cells") or [])}}
        return {"ok": True, "result": {}}

    state["handler"] = handler

    with panel_client() as tc:
        # HTML contains Drawing & Auto-Dim tab, FF&E Explorer, and Studio UI/UX upgrades
        html = tc.get("/").text
        for token in (
            "sec-drawing", "autoDimCard", "adModeSeg", "adDetailSeg", "adDimStd",
            "btnAdPreview", "btnAdRun", 'data-kind="ffe"', "btnDrwQuickFfeXlsx", "btnFfeMakeWs",
            "topContextBar", "topLayerSel", "cmdPaletteModal", "btnThemeToggle",
            "vpSubTabSeg", "markupSizeSeg", 'data-tool="text"', "rfiHistoryHost",
            "adDiagramHost", "data-ffe-cat", "data-ffe-sort", "data-ffe-fld",
            'html[data-theme="dark"]',
        ):
            assert token in html

        # 1. Dim context
        r_ctx = tc.get("/api/drawing/dim-context")
        assert r_ctx.status_code == 200
        assert r_ctx.json()["active_standard"] == "D/DOCK"
        assert r_ctx.json()["viewports"][0]["scale"] == 50.0

        # 2. Auto-dimension validation & reserved layer guard
        assert tc.post("/api/drawing/auto-dimension", json={"mode": "bogus"}).status_code == 400
        assert tc.post("/api/drawing/auto-dimension", json={"mode": "viewports", "detail_level": "extreme"}).status_code == 400
        assert tc.post("/api/drawing/auto-dimension", json={"mode": "design_layer", "layers": ["00 Existing Situation"]}).status_code == 400
        assert tc.post("/api/drawing/auto-dimension", json={"mode": "design_layer", "layers": []}).status_code == 400

        # 3. Auto-dimension preview + execute
        r_prev = tc.post("/api/drawing/auto-dimension", json={"mode": "viewports", "detail_level": "detailed", "dim_standard": "D/DOCK", "sides": ["top", "right"], "dry_run": True})
        assert r_prev.status_code == 200
        assert r_prev.json()["centered_text"] is True
        assert r_prev.json()["total_planned"] == 8
        assert r_prev.json()["total_created"] == 0

        r_run = tc.post("/api/drawing/auto-dimension", json={"mode": "design_layer", "layers": ["00-Builders plan"], "detail_level": "rooms", "dim_standard": "auto", "dry_run": False})
        assert r_run.status_code == 200
        assert r_run.json()["total_created"] == 8

        # 4. FF&E load
        r_ffe = tc.post("/api/ffe/load", json={"include_2d_geometry": True})
        assert r_ffe.status_code == 200
        assert r_ffe.json()["total_instances"] == 10
        assert r_ffe.json()["unique_types"] == 2

        # 5. FF&E Excel (.xlsx) 3-sheet export
        r_xlsx = tc.post("/api/ffe/export", json={"format": "xlsx", "doc_name": "Hotel_Testfit.vwx"})
        assert r_xlsx.status_code == 200
        assert "FFE_Schedule_Hotel_Testfit.xlsx" in r_xlsx.headers["content-disposition"]
        wb = openpyxl.load_workbook(io.BytesIO(r_xlsx.content), data_only=False)
        assert wb.sheetnames == ["FF&E Schedule", "By Category", "By Room"]
        ws_main = wb["FF&E Schedule"]
        assert ws_main["A5"].value == "FFE-001"
        assert "=IF(ISNUMBER(P5), K5*P5" in str(ws_main["Q5"].value)
        assert "=SUM(K5:K6)" == str(ws_main["K7"].value)

        # 6. FF&E CSV export
        r_csv = tc.post("/api/ffe/export", json={"format": "csv", "ffe_data": sample_ffe, "doc_name": "Hotel_Testfit.vwx"})
        assert r_csv.status_code == 200
        assert "FFE-001" in r_csv.text
        assert "WC Wall Hung" in r_csv.text

        # 7. FF&E native Vectorworks Worksheet creation
        r_ws = tc.post("/api/ffe/create-worksheet", json={"name": "FF&E Schedule", "schedule": sample_ffe["schedule"]})
        assert r_ws.status_code == 200
        assert r_ws.json()["rows"] == 2

        # 8. FF&E JSON export
        r_json = tc.post("/api/ffe/export", json={"format": "json", "ffe_data": sample_ffe, "doc_name": "Hotel_Testfit.vwx"})
        assert r_json.status_code == 200
        assert r_json.json()["total_instances"] == 10


def test_planning_room_finishes_joinery_qa_and_twoway_sync(wired_mock_bridge):
    import base64
    import io
    import openpyxl

    _srv, state = wired_mock_bridge

    def handler(req):
        if req.get("method") == "run_command":
            p = req.get("params") or {}
            cmd = p.get("command")
            args = p.get("args") or {}
            if cmd == "room_finish_takeoff":
                return {
                    "ok": True,
                    "result": {
                        "rooms_count": 1,
                        "rollup_count": 2,
                        "total_floor_area_m2": 24.5,
                        "total_wall_area_m2": 58.8,
                        "source_mode": "spaces",
                        "data_health": {"rooms_count": 1, "rooms_complete": 1, "rooms_missing_finishes": 0, "completeness_pct": 100.0, "missing_uuids": []},
                        "rollup": [
                            {"finish_type": "Floor", "finish_code": "FL-01 Oak", "rooms_count": 1, "rooms": "101 Lounge", "total_area_m2": 24.5, "total_length_m": 0.0},
                            {"finish_type": "Wall", "finish_code": "WL-02 Lime", "rooms_count": 1, "rooms": "101 Lounge", "total_area_m2": 58.8, "total_length_m": 0.0},
                        ],
                        "rooms": [
                            {"uuid": "sp-1", "number": "101", "name": "Lounge", "layer": "00-BP", "area_m2": 24.5, "perimeter_m": 21.0, "ceiling_height_m": 2.8, "wall_area_m2": 58.8, "floor_finish": "FL-01 Oak", "baseboard_finish": "BB-01", "wall_finish": "WL-02 Lime", "ceiling_finish": "CL-01", "missing_finishes": []},
                        ],
                    },
                }
            if cmd == "joinery_schedule":
                return {
                    "ok": True,
                    "result": {
                        "total_units": 3,
                        "unique_types": 1,
                        "schedule": [
                            {"code": "JN-001", "kind": "Base Cabinet", "item_name": "Kitchen Base 600", "pio_type": "Base Cabinet", "rooms": "101 Kitchen", "layer": "00-FP", "class": "72 MILLWORK-new", "width_mm": 600, "depth_mm": 600, "height_mm": 850, "qty": 3, "door_finish": "Oak Veneer", "carcass_finish": "Birch", "top_finish": "Quartz", "edge_banding": "2mm ABS", "hardware": "Black Pull", "cutouts": "Sink", "manufacturer": "Studio", "notes": "", "uuids": ["j1", "j2", "j3"]},
                        ],
                    },
                }
            if cmd == "record_qa_audit":
                return {
                    "ok": True,
                    "result": {
                        "formats": [{"name": "FFE_Spec", "count": 2, "fields_count": 2, "is_ifc": False}],
                        "active_record": "FFE_Spec",
                        "object_count": 2,
                        "data_tags_count": 5,
                        "completeness_pct": 75.0,
                        "field_stats": [{"field": "SKU", "filled": 2, "blank": 0, "fill_pct": 100.0, "samples": ["A1"]}, {"field": "Finish", "filled": 1, "blank": 1, "fill_pct": 50.0, "samples": ["Oak"]}],
                        "issues_count": 1,
                        "issues": [{"uuid": "u-2", "layer": "00-FP", "class": "82-Furn", "name": "Chair", "blank_count": 1, "blank_fields": ["Finish"]}],
                    },
                }
            if cmd == "export_record_table":
                return {
                    "ok": True,
                    "result": {
                        "record_name": "FFE_Spec",
                        "columns": ["VW_UUID", "Layer", "Class", "Object", "SKU", "Finish"],
                        "record_fields": ["SKU", "Finish"],
                        "row_count": 1,
                        "rows": [["u-2", "00-FP", "82-Furn", "Chair", "A1", ""]],
                    },
                }
            if cmd == "sync_record_updates":
                return {
                    "ok": True,
                    "result": {
                        "record_name": args.get("record_name"),
                        "dry_run": bool(args.get("dry_run")),
                        "rows_checked": len(args.get("rows") or []),
                        "changes_count": 1,
                        "objects_affected": 1,
                        "objects_updated": 0 if args.get("dry_run") else 1,
                        "missing_uuids": [],
                        "skipped_reserved": [],
                        "unattached": [],
                        "errors": [],
                        "changes": [{"uuid": "u-2", "layer": "00-FP", "object": "Chair", "field": "Finish", "old": "", "new": "Walnut"}],
                    },
                }
        return {"ok": True, "result": {}}

    state["handler"] = handler
    with panel_client() as tc:
        html = tc.get("/").text
        for tok in ("sec-planning", "btnPlanUpload", "sec-dataqa", 'data-kind="finishes"', 'data-kind="joinery"', "btnSchExportJson", "recordQaCard", "recordSyncCard", "btnSyncUpload", "btnSyncApply"):
            assert tok in html

        # 1. Room Finish Takeoff + 2-sheet Excel
        r_rf = tc.post("/api/takeoff/room-finishes", json={})
        assert r_rf.status_code == 200
        assert r_rf.json()["rollup_count"] == 2
        r_rfx = tc.post("/api/takeoff/room-finishes/export", json={"format": "xlsx", "doc_name": "JOAN.vwx"})
        assert r_rfx.status_code == 200
        wb_rf = openpyxl.load_workbook(io.BytesIO(r_rfx.content))
        assert wb_rf.sheetnames == ["Material Rollup", "Room Finishes"]

        # 2. Cabinetry & Joinery + Excel
        r_jn = tc.post("/api/joinery/load", json={})
        assert r_jn.status_code == 200
        assert r_jn.json()["total_units"] == 3
        r_jnx = tc.post("/api/joinery/export", json={"format": "xlsx", "doc_name": "JOAN.vwx"})
        assert r_jnx.status_code == 200

        # 3. Record QA Auditor
        r_qa = tc.post("/api/data/qa-audit", json={"record_name": "FFE_Spec"})
        assert r_qa.status_code == 200
        assert r_qa.json()["completeness_pct"] == 75.0

        # 4. Two-Way Record Sync: Export -> Edit CSV -> Dry-Run Diff -> Apply
        r_exp = tc.post("/api/data/sync-export", json={"record_name": "FFE_Spec", "format": "csv"})
        assert r_exp.status_code == 200
        assert "VW_UUID" in r_exp.text

        edited_csv = "VW_UUID,Layer,Class,Object,SKU,Finish\nu-2,00-FP,82-Furn,Chair,A1,Walnut\n"
        b64_csv = base64.b64encode(edited_csv.encode("utf-8")).decode("ascii")
        r_prev = tc.post("/api/data/sync-preview", json={"record_name": "FFE_Spec", "filename": "edited.csv", "content_base64": b64_csv})
        assert r_prev.status_code == 200
        assert r_prev.json()["dry_run"] is True
        assert r_prev.json()["changes_count"] == 1
        assert r_prev.json()["changes"][0]["new"] == "Walnut"

        r_app = tc.post("/api/data/sync-apply", json={"record_name": "FFE_Spec", "rows": r_prev.json()["parsed_rows"]})
        assert r_app.status_code == 200
        assert r_app.json()["objects_updated"] == 1


def test_auto_tag_endpoints_and_ui(wired_mock_bridge):
    _srv, state = wired_mock_bridge
    seen: list[tuple[str, dict]] = []

    def handler(req):
        method = req.get("method")
        p = req.get("params") or {}
        if method == "run_command":
            cmd = p.get("command")
            args = p.get("args") or {}
            seen.append((cmd, args))
            if cmd == "list_tag_context":
                return {
                    "ok": True,
                    "result": {
                        "active_layer": "FDL01",
                        "data_tag_styles": ["LF Tags", "FF Tags", "FFL TAG FLOOR"],
                        "tag_symbols": ["WD ID-TAG DDOCK"],
                        "classes": [
                            "82 STANDARD FURNITURE-text & dimensions",
                            "63 LIGHTING-text & dimensions",
                            "42 INNER WALL FINISH-text & dimensions",
                            "43 FLOOR FINISH-TAGS",
                            "60 E INSTALLATIONS-text & dimensions",
                        ],
                        "design_layers": [
                            {
                                "name": "FDL01",
                                "scale": 50.0,
                                "active": True,
                                "reserved": False,
                                "counts": {"furniture": 12, "lighting": 8, "walls": 10, "plinths": 4, "electrical": 15},
                                "total_items": 49,
                                "existing_data_tags": 3,
                            },
                            {
                                "name": "00 Existing Situation",
                                "scale": 50.0,
                                "active": False,
                                "reserved": True,
                                "counts": {"furniture": 0, "lighting": 0, "walls": 0, "plinths": 0, "electrical": 0},
                                "total_items": 0,
                                "existing_data_tags": 0,
                            },
                        ],
                        "categories": [
                            {"id": "furniture", "label": "Furniture", "count": 12, "default_style": "LF Tags", "default_class": "82 STANDARD FURNITURE-text & dimensions"},
                            {"id": "lighting", "label": "Lighting", "count": 8, "default_style": "__studio_badge__", "default_class": "63 LIGHTING-text & dimensions"},
                            {"id": "walls", "label": "Walls", "count": 10, "default_style": "__studio_badge__", "default_class": "42 INNER WALL FINISH-text & dimensions"},
                            {"id": "plinths", "label": "Plinths", "count": 4, "default_style": "FFL TAG FLOOR", "default_class": "43 FLOOR FINISH-TAGS"},
                            {"id": "electrical", "label": "Electrical", "count": 15, "default_style": "__studio_badge__", "default_class": "60 E INSTALLATIONS-text & dimensions"},
                        ],
                        "total_existing_data_tags": 3,
                    },
                }
            if cmd == "auto_tag_elements":
                dry = bool(args.get("dry_run"))
                cats = args.get("categories") or []
                return {
                    "ok": True,
                    "result": {
                        "dry_run": dry,
                        "skip_already_tagged": bool(args.get("skip_already_tagged", True)),
                        "offset_mm": float(args.get("offset_mm", 0.0)),
                        "layers": args.get("layers") or [],
                        "categories": [
                            {
                                "category": c,
                                "label": c.capitalize(),
                                "mode": "data_tag" if c == "furniture" else "badge",
                                "style_used": "LF Tags" if c == "furniture" else "__studio_badge__",
                                "class_used": "82 STANDARD FURNITURE-text & dimensions",
                                "found": 5,
                                "already_tagged": 1,
                                "planned": 4,
                                "created": 0 if dry else 4,
                                "errors": 0,
                                "uuids": [] if dry else ["tag-u1"],
                            }
                            for c in cats
                        ],
                        "layer_reports": [],
                        "total_found": 5 * len(cats),
                        "total_already_tagged": len(cats),
                        "total_planned": 4 * len(cats),
                        "total_created": 0 if dry else 4 * len(cats),
                        "total_errors": 0,
                    },
                }
        return {"ok": True, "result": {}}

    state["handler"] = handler
    with panel_client() as tc:
        html = tc.get("/").text
        for tok in ("autoTagCard", "atCategoryBody", "btnAtRefresh", "btnAtPreview", "btnAtRun", "atSkipExisting", 'postJson("/api/drawing/auto-tag"'):
            assert tok in html

        # 1. Context discovery
        r_ctx = tc.get("/api/drawing/tag-context")
        assert r_ctx.status_code == 200
        ctx = r_ctx.json()
        assert ctx["ok"] is True
        assert "LF Tags" in ctx["data_tag_styles"]
        assert len(ctx["categories"]) == 5

        # 2. Validation & reserved layer guard
        assert tc.post("/api/drawing/auto-tag", json={"layers": []}).status_code == 400
        r_res = tc.post("/api/drawing/auto-tag", json={"layers": ["00 Existing Situation"], "categories": ["furniture"]})
        assert r_res.status_code == 400
        assert "reserved" in r_res.json()["error"]["message"].lower() or "existing" in r_res.json()["error"]["message"].lower()
        assert tc.post("/api/drawing/auto-tag", json={"layers": ["FDL01"], "categories": ["unknown"]}).status_code == 400

        # 3. Dry-run preview
        r_prev = tc.post(
            "/api/drawing/auto-tag",
            json={
                "layers": ["FDL01"],
                "categories": ["furniture", "lighting", "walls", "plinths", "electrical"],
                "style_map": {"furniture": "LF Tags", "plinths": "FFL TAG FLOOR"},
                "dry_run": True,
            },
        )
        assert r_prev.status_code == 200
        prev = r_prev.json()
        assert prev["dry_run"] is True
        assert prev["total_planned"] == 20
        assert prev["total_created"] == 0

        # 4. Execute tagging
        r_run = tc.post(
            "/api/drawing/auto-tag",
            json={
                "layers": ["FDL01"],
                "categories": ["furniture", "electrical"],
                "skip_already_tagged": True,
                "dry_run": False,
            },
        )
        assert r_run.status_code == 200
        run = r_run.json()
        assert run["dry_run"] is False
        assert run["total_created"] == 8
        assert seen[-1][0] == "auto_tag_elements"
        assert seen[-1][1]["layers"] == ["FDL01"]


def test_studio_all_six_upgrades(wired_mock_bridge, tmp_path, monkeypatch):
    import io
    import json
    import time
    import openpyxl

    _srv, state = wired_mock_bridge
    monkeypatch.setenv("VW_MCP_PRESETS_PATH", str(tmp_path / "studio_presets.json"))
    seen: list[tuple[str, dict]] = []

    def handler(req):
        method = req.get("method")
        p = req.get("params") or {}
        if method == "host_info":
            return {"ok": True, "result": {"doc_name": "Project Nova.vwx"}}
        if method == "export_pdf":
            from pathlib import Path
            Path(p["path"]).write_bytes(b"%PDF-1.4\n%%EOF\n")
            return {"ok": True, "result": {"path": p["path"]}}
        if method == "run_command":
            cmd = p.get("command")
            args = p.get("args") or {}
            seen.append((cmd, args))
            if cmd == "focus_objects":
                return {"ok": True, "result": {"selected": len(args.get("uuids") or []), "layer": args.get("layer") or "FDL01", "missing": []}}
            if cmd == "sync_record_updates":
                return {"ok": True, "result": {"record_name": args.get("record_name"), "objects_updated": len(args.get("rows") or []), "changes_count": len(args.get("rows") or [])}}
            if cmd == "auto_tag_elements":
                return {"ok": True, "result": {"mode": args.get("mode"), "dry_run": args.get("dry_run"), "avoid_overlap": args.get("avoid_overlap"), "attach_record": args.get("attach_record"), "categories": [], "layer_reports": [], "total_found": 4, "total_already_tagged": 0, "total_planned": 4, "total_created": 0 if args.get("dry_run") else 4, "total_nudged": 1, "total_records_attached": 2, "total_errors": 0}}
            if cmd == "auto_dimension":
                return {"ok": True, "result": {"mode": args.get("mode"), "detail_level": args.get("detail_level"), "include_openings": args.get("include_openings"), "stagger_short": args.get("stagger_short"), "dim_standard": "D/DOCK", "dim_class": "Dimension", "targets": [], "total_planned": 6, "total_created": 0, "total_cleared": 0, "total_errors": 0}}
            if cmd == "ffe_schedule":
                return {
                    "ok": True,
                    "result": {
                        "total_instances": 3,
                        "unique_types": 1,
                        "schedule": [
                            {
                                "code": "F-01",
                                "category": "Furniture",
                                "name": "Lounge Chair",
                                "description": "Oak frame lounge chair",
                                "rooms": ["Lobby"],
                                "layers": ["00-FP"],
                                "width_mm": 750,
                                "depth_mm": 800,
                                "height_mm": 820,
                                "qty": 3,
                                "manufacturer": "Vitra",
                                "supplier": "Studio Supply",
                                "sku": "VIT-01",
                                "phase": "Proposed",
                                "lead_time": "6 wks",
                                "status": "Specified",
                                "finish": "Oak / Wool",
                                "unit_cost": 1200.0,
                                "notes": "",
                                "uuids": ["u-1", "u-2", "u-3"],
                            }
                        ],
                        "by_category": [{"category": "Furniture", "unique_types": 1, "total_qty": 3, "total_cost": 3600.0}],
                        "by_room": [],
                    },
                }
            if cmd == "health_check":
                return {"ok": True, "result": {"score": 96, "counts": {"error": 0, "warning": 1, "info": 0}, "findings": []}}
            if cmd == "record_qa_audit":
                return {"ok": True, "result": {"completeness_pct": 92.0, "blank_field_count": 2, "formats": [], "issues": []}}
            if cmd == "update_viewports":
                return {"ok": True, "result": {"updated": 1}}
            if cmd == "list_layers":
                return {"ok": True, "result": {"layers": [{"name": "A-101", "type": "sheet", "page_size": "A1", "orientation": "landscape", "dpi": 300, "viewport_count": 1}]}}
        return {"ok": True, "result": {}}

    state["handler"] = handler
    with panel_client() as tc:
        # 1. Modular HTML includes all new controls and stays zero-CDN
        html = tc.get("/").text
        for tok in (
            "sec-handover", "btnHoStart", "btnHoCancel", "hoProgressWrap",
            "presetModalBackdrop", "btnPresetsOpen", "qaBulkFixBar", "btnQaBulkFix",
            "atModeSeg", "atAvoidOverlap", "atAttachRecord", "adIncludeOpenings",
            "docSwitchBanner", "schFfeTemplate", "drwFfeTemplate",
            "tutorialDrawer", "btnTopGuide", "tutModeSeg", "btnTutLearned", "TUTORIALS",
        ):
            assert tok in html

        # 2. Object Locate (/api/objects/focus)
        assert tc.post("/api/objects/focus", json={}).status_code == 400
        r_foc = tc.post("/api/objects/focus", json={"uuids": ["u-1"], "layer": "00-FP"})
        assert r_foc.status_code == 200
        assert r_foc.json()["selected"] == 1
        assert seen[-1][0] == "focus_objects"

        # 3. Record QA Inline Bulk-Fix
        assert tc.post("/api/data/qa-bulk-fix", json={"record_name": "FFE"}).status_code == 400
        r_fix = tc.post("/api/data/qa-bulk-fix", json={"record_name": "FFE_Spec", "field": "Supplier", "value": "Vitra NL", "uuids": ["u-1", "u-2"]})
        assert r_fix.status_code == 200
        assert r_fix.json()["objects_updated"] == 2

        # 4. Auto-Tag Viewport Mode + Collision + Attach Record & Auto-Dim Openings
        r_vtag = tc.post("/api/drawing/auto-tag", json={
            "mode": "viewports",
            "viewports": [{"sheet": "A-101", "viewport": "VP-1"}],
            "categories": ["furniture", "lighting"],
            "avoid_overlap": True,
            "draw_leaders": True,
            "attach_record": "FFE_Spec",
            "dry_run": False,
        })
        assert r_vtag.status_code == 200
        assert r_vtag.json()["mode"] == "viewports"
        assert r_vtag.json()["total_nudged"] == 1
        assert r_vtag.json()["total_records_attached"] == 2

        r_adim = tc.post("/api/drawing/auto-dimension", json={
            "mode": "viewports",
            "detail_level": "rooms",
            "include_openings": True,
            "stagger_short": True,
            "dry_run": True,
        })
        assert r_adim.status_code == 200
        assert r_adim.json()["include_openings"] is True

        # 5. FF&E Excel Export Templates (client_presentation & procurement_qs)
        for tmpl, expected_col in (("client_presentation", "Dimensions (W×D×H mm)"), ("procurement_qs", "Extended Cost")):
            r_x = tc.post("/api/ffe/export", json={"format": "xlsx", "doc_name": "Project Nova.vwx", "template": tmpl})
            assert r_x.status_code == 200
            wb = openpyxl.load_workbook(io.BytesIO(r_x.content))
            hdrs = [wb["FF&E Schedule"].cell(row=4, column=c).value for c in range(1, 14)]
            assert expected_col in hdrs

        # 6. Studio Presets CRUD + Import
        r_pl = tc.get("/api/presets")
        assert r_pl.status_code == 200
        names = [p["name"] for p in r_pl.json()["presets"]]
        assert "D/DOCK Standard" in names

        r_ps = tc.post("/api/presets", json={"name": "Studio Test Preset", "description": "Custom test", "auto_dim": {"detail_level": "detailed"}})
        assert r_ps.status_code == 200
        assert any(p["name"] == "Studio Test Preset" for p in r_ps.json()["presets"])

        r_pi = tc.post("/api/presets/import", json={"data": [{"name": "Imported Preset", "handover": {"publish_dwg": True}}]})
        assert r_pi.status_code == 200
        assert r_pi.json()["imported"] == 1

        r_pd = tc.request("DELETE", "/api/presets", json={"name": "Studio Test Preset"})
        assert r_pd.status_code == 200
        assert r_pd.json()["deleted"] == "Studio Test Preset"

        # 7. Handover Pipeline Job + Live Status + Manifest on Disk
        out_root = tmp_path / "handover_out"
        r_ho = tc.post("/api/handover/start", json={
            "doc_name": "Project Nova.vwx",
            "sheets": ["A-101"],
            "output_dir": str(out_root),
            "issue_label": "RevB",
            "run_qa_gate": True,
            "update_viewports": True,
            "publish_pdf": True,
            "publish_dwg": False,
            "export_ffe": True,
            "ffe_template": "procurement_qs",
            "export_register": True,
        })
        assert r_ho.status_code == 200
        jid = r_ho.json()["job_id"]

        snap = None
        for _ in range(50):
            r_st = tc.get(f"/api/jobs/{jid}")
            assert r_st.status_code == 200
            snap = r_st.json()["job"]
            if snap["status"] != "running":
                break
            time.sleep(0.05)
        assert snap is not None and snap["status"] == "done"
        mpath = snap["result"]["manifest_path"]
        manifest = json.loads(open(mpath, encoding="utf-8").read())
        kinds = {f["kind"] for f in manifest["files"]}
        assert {"pdf", "ffe_schedule", "drawing_register"}.issubset(kinds)

        # SSE endpoint replays terminal snapshot cleanly
        r_sse = tc.get(f"/api/jobs/{jid}/events")
        assert r_sse.status_code == 200
        assert "data: " in r_sse.text


def test_landing_page_auth_and_per_user_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("VW_MCP_USERS_DIR", str(tmp_path / "users"))
    monkeypatch.setenv("VW_MCP_PRESETS_PATH", str(tmp_path / "global_presets.json"))

    with panel_client() as tc:
        # 1. Landing page & sidebar branding (dropped "VW" from visible brand)
        html = tc.get("/").text
        for tok in (
            "landingGate",
            'aria-label="D/DOCK"',
            'aria-label="studio panel"',
            "btnLandingRevealLogin",
            "landingLoginCard",
            "userWorkspaceModal",
            "btnUserWorkspace",
            '<div class="brand-title">Studio Panel</div>',
        ):
            assert tok in html
        assert "VW Studio Panel" not in html

        # 2. Register User A (with PIN)
        r_a = tc.post("/api/auth/register", json={"display_name": "Shane", "role": "Design Director", "pin": "1234"})
        assert r_a.status_code == 200
        uid_a = r_a.json()["user"]["user_id"]
        assert r_a.json()["user"]["has_pin"] is True

        # Save a project, history entry, and custom preset for User A
        r_p = tc.post("/api/user/projects", json={"doc_name": "JOAN_FD_01.vwx", "client": "JOAN", "phase": "FD", "pinned": True})
        assert r_p.status_code == 200
        assert r_p.json()["project"]["client"] == "JOAN"

        r_h = tc.post("/api/user/history", json={"doc_name": "JOAN_FD_01.vwx", "message": "Auto-Tag placed 37 furniture tags"})
        assert r_h.status_code == 200 and r_h.json()["saved"] is True

        r_pr = tc.post("/api/presets", json={"name": "Shane Secret Preset", "auto_dim": {"detail_level": "detailed"}})
        assert r_pr.status_code == 200

        # 3. Register User B -> must have completely isolated projects, history, and custom presets
        r_b = tc.post("/api/auth/register", json={"display_name": "Emma", "role": "Interior Architect", "pin": ""})
        assert r_b.status_code == 200
        r_bp = tc.get("/api/user/projects").json()
        assert r_bp["projects"] == []
        assert r_bp["history"] == []
        r_bpr = tc.get("/api/presets").json()
        assert not any(p["name"] == "Shane Secret Preset" for p in r_bpr["presets"])

        # 4. Logout & test PIN authentication back into User A
        assert tc.post("/api/auth/logout", json={}).status_code == 200
        assert tc.get("/api/auth/users").json()["current_user"] is None

        assert tc.post("/api/auth/login", json={"user_id": uid_a, "pin": "0000"}).status_code == 401
        r_ok = tc.post("/api/auth/login", json={"user_id": uid_a, "pin": "1234"})
        assert r_ok.status_code == 200
        assert len(r_ok.json()["projects"]) == 1
        assert r_ok.json()["projects"][0]["doc_name"] == "JOAN_FD_01.vwx"
        assert len(r_ok.json()["history"]) == 1
        assert any(p["name"] == "Shane Secret Preset" for p in tc.get("/api/presets").json()["presets"])

        # 5. Delete saved project
        pid = r_ok.json()["projects"][0]["id"]
        r_del = tc.request("DELETE", "/api/user/projects", json={"id": pid})
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True
        assert r_del.json()["projects"] == []


def test_demo_preview_mode_sandbox_and_security(tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    from vectorworks_mcp import client as client_mod
    from vectorworks_mcp import web_ui as wu
    from vectorworks_mcp.demo_bridge import DemoVWClient

    demo_sandbox = tmp_path / "demo_box"
    monkeypatch.setattr(wu, "_DEMO_MODE", True)
    monkeypatch.setattr(wu, "_DEMO_SANDBOX_DIR", demo_sandbox)
    monkeypatch.setattr(client_mod, "_default_client", DemoVWClient(sandbox_dir=demo_sandbox))
    monkeypatch.setenv("VW_MCP_USERS_DIR", str(demo_sandbox / "users"))
    monkeypatch.setenv("VW_MCP_PRESETS_PATH", str(demo_sandbox / "presets.json"))

    app = wu.create_web_app(token=TEST_TOKEN, demo_mode=True, allow_remote_host=True)
    with TestClient(
        app,
        base_url="http://demo.example.local:8768",
        headers={"X-VW-Panel-Token": TEST_TOKEN},
    ) as tc:
        # 1. Remote LAN / tunnel Host header allowed ONLY in demo_mode + allow_remote_host
        r_idx = tc.get("/")
        assert r_idx.status_code == 200
        assert "topDemoBadge" in r_idx.text

        # 2. Live status reports demo_mode=True and realistic JOAN demo doc without VW running
        r_st = tc.get("/api/status")
        assert r_st.status_code == 200
        st = r_st.json()
        assert st["connected"] is True
        assert st["demo_mode"] is True
        assert st["host_info"]["doc_name"] == "JOAN_HQ_FD_Demo.vwx"

        # 3. Dangerous endpoints (/api/python, /api/pick-file) are strictly blocked with 403
        assert tc.post("/api/python", json={"code": "print(1)"}).status_code == 403
        assert tc.post("/api/pick-file", json={}).status_code == 403

        # 4. Interactive demo endpoints work end-to-end (capture PNG, Auto-Tag, FF&E Excel)
        r_cap = tc.post("/api/capture", json={})
        assert r_cap.status_code == 200
        assert r_cap.json()["image_base64"].startswith("iVBOR")

        r_tag = tc.post("/api/drawing/auto-tag", json={"layers": ["00-FP"], "categories": ["furniture", "lighting"], "dry_run": False})
        assert r_tag.status_code == 200
        assert r_tag.json()["total_created"] > 0

        r_ffe = tc.post("/api/ffe/export", json={"format": "xlsx", "template": "client_presentation"})
        assert r_ffe.status_code == 200
        assert len(r_ffe.content) > 1000

        # 5. Any file export path is strictly confined inside demo_sandbox (never real ~/Desktop)
        r_rfi = tc.post("/api/rfi/export", json={"rfi_id": "RFI-DEMO", "title": "Test", "png_base64": r_cap.json()["image_base64"], "output_dir": "~/Desktop/ShouldNotTouch"})
        assert r_rfi.status_code == 200
        assert str(demo_sandbox.resolve()) in r_rfi.json()["output_dir"]


def test_ai_complexity_router_and_draw_endpoints(wired_mock_bridge, tmp_path, monkeypatch):
    from vectorworks_mcp import ai_router as AR
    from vectorworks_mcp.server import create_server

    _srv, state = wired_mock_bridge
    monkeypatch.setenv("VW_MCP_AI_CONFIG_PATH", str(tmp_path / "ai_router_config.json"))
    seen: list[tuple[str, dict]] = []

    def handler(req):
        method = req.get("method")
        p = req.get("params") or {}
        if method == "host_info":
            return {"ok": True, "result": {"doc_name": "JOAN.vwx", "units": {"unit_mark": "mm"}}}
        if method == "run_command":
            cmd = p.get("command")
            args = p.get("args") or {}
            seen.append((cmd, args))
            if cmd == "list_layers":
                return {"ok": True, "result": {"active_layer": "00-FP", "layers": [{"name": "00-FP", "type": "design", "object_count": 120}]}}
            if cmd == "list_symbols":
                return {"ok": True, "result": {"symbols": ["Chair-01", "Desk-1600"]}}
            if cmd == "auto_dimension":
                return {"ok": True, "result": {"total_planned": 14, "total_created": 0, "dry_run": True}}
            if cmd == "draw_batch":
                return {"ok": True, "result": {"created": len(args.get("ops") or []), "uuids": ["ai-u1"]}}
        return {"ok": True, "result": {}}

    state["handler"] = handler

    # Verify MCP tools are registered
    _mcp, reg_tools = create_server()
    for tname in ("vw_classify_complexity", "vw_ai_router_config", "vw_ai_draw"):
        assert tname in reg_tools

    with panel_client() as tc:
        html = tc.get("/").text
        for tok in ("aiDrawRouterCard", "aiDrawPrompt", "aiModeSeg", "btnAiPreview", "btnAiDraw", "aiConfigPanel"):
            assert tok in html

        # 1. Config save + API key masking (raw key never exposed)
        r_cfg = tc.post("/api/ai/config", json={
            "provider": "anthropic",
            "fast_model": "claude-haiku-4-5",
            "pro_model": "claude-sonnet-4-6",
            "pro_threshold": 60,
            "api_key": "sk-ant-super-secret-9999",
        })
        assert r_cfg.status_code == 200
        cfg = r_cfg.json()
        assert cfg["provider"] == "anthropic"
        assert cfg["fast_model"] == "claude-haiku-4-5"
        assert cfg["pro_model"] == "claude-sonnet-4-6"
        assert "super-secret" not in str(cfg)
        assert cfg["providers"]["anthropic"]["key_mask"] == "••••9999"

        # 2. Complexity classification across all 3 tiers
        r0 = tc.post("/api/ai/classify", json={"prompt": "Auto-dimension all sheet viewports"}).json()
        assert r0["tier"] == "deterministic"
        assert r0["recommended_subagent_model"] == "none"

        r1 = tc.post("/api/ai/classify", json={"prompt": "Draw a 3200 x 900 mm reception desk rectangle"}).json()
        assert r1["tier"] == "fast"
        assert r1["model"] == "claude-haiku-4-5"
        assert r1["recommended_subagent_model"] == "flash"

        r2 = tc.post("/api/ai/classify", json={
            "prompt": "Test-fit 16 workstations and 2 acoustic meeting rooms with 900mm wheelchair circulation clearances, custom millwork pantry, and verify visually"
        }).json()
        assert r2["tier"] == "pro"
        assert r2["model"] == "claude-sonnet-4-6"
        assert r2["score"] >= 60
        assert r2["recommended_subagent_model"] == "pro"

        # Manual override works
        r_ov = tc.post("/api/ai/classify", json={"prompt": "Draw a circle", "mode": "pro"}).json()
        assert r_ov["tier"] == "pro"
        assert r_ov["override"] is True

        # 3. Reserved layer guard
        assert tc.post("/api/ai/draw", json={"prompt": "Draw a wall", "layer": "00 Existing Situation"}).status_code == 400

        # 4. Tier 0 direct execution (zero LLM calls)
        r_d0 = tc.post("/api/ai/draw", json={"prompt": "Auto-dimension all sheet viewports", "dry_run": True})
        assert r_d0.status_code == 200
        assert r_d0.json()["routing"]["tier"] == "deterministic"
        assert any(c == "auto_dimension" for c, _ in seen)

        # 5. Tier 2 mocked LLM plan -> validated draw_batch execution
        def fake_llm(provider, model, sys_prompt, user_prompt):
            assert provider == "anthropic"
            assert model == "claude-sonnet-4-6"
            return {
                "summary": "Laid out acoustic meeting room with 900mm clearance",
                "ops": [
                    {"op": "wall", "x1": 0, "y1": 0, "x2": 5000, "y2": 0, "thickness": 150, "height": 2800},
                    {"op": "rectangle", "x1": 1000, "y1": 1000, "x2": 4000, "y2": 2200},
                    {"op": "evil_exec", "code": "rm -rf /"},  # must be stripped by whitelist!
                ],
            }

        monkeypatch.setattr(AR, "_call_provider_for_plan", fake_llm)
        r_d2 = tc.post("/api/ai/draw", json={
            "prompt": "Test-fit 16 workstations and 2 acoustic meeting rooms with 900mm wheelchair circulation and verify visually",
            "layer": "00-FP",
            "dry_run": False,
        })
        assert r_d2.status_code == 200
        d2 = r_d2.json()
        assert d2["routing"]["tier"] == "pro"
        assert d2["ops_count"] == 2
        assert all(op["op"] != "evil_exec" for op in d2["ops"])
        assert seen[-1][0] == "draw_batch"


def test_simple_and_bim_interface_switch_markup():
    """Simple mode keeps Inspect & Review, Clean Drawing, Schedules & FF&E; BIM reveals everything else."""
    with panel_client() as tc:
        html = tc.get("/").text
    assert 'id="uiModeSeg"' in html
    assert 'data-ui-mode="simple"' in html
    assert 'data-ui-mode="bim"' in html
    assert 'html[data-ui-mode="simple"] [data-bim-only="true"]' in html

    # Simple-visible nav items must NOT have data-bim-only="true"
    for sec in ("statistics", "health", "viewport", "planning", "clean", "schedules"):
        assert f'data-section="{sec}"' in html
        assert f'data-section="{sec}" data-bim-only="true"' not in html

    # BIM-only nav items MUST have data-bim-only="true"
    for sec in ("drawing", "dataqa", "viewports", "publish", "handover", "audits"):
        assert f'data-section="{sec}" data-bim-only="true"' in html


def test_dark_mode_high_contrast_monochrome_rules():
    """Verify dark mode never uses dark-on-dark or white-on-white buttons, icons, switches, or charts."""
    with panel_client() as tc:
        html = tc.get("/").text
    assert "--surface-2:" in html
    assert "--line:" in html
    assert "html[data-theme=\"dark\"] .btn-primary {" in html
    assert "html[data-theme=\"dark\"] .btn-accent {" in html
    assert "html[data-theme=\"dark\"] .switch input:checked + .switch-track::after" in html
    assert "html[data-theme=\"dark\"] .filter-pill.active" in html
    assert "html[data-theme=\"dark\"] .nav-item svg" in html
    assert "CHART_PALETTE_DARK" in html
    assert 'fill="var(--ink)"' in html
    assert 'stroke="var(--accent)"' in html


def test_auth_delete_profile_clears_session_and_disk(tmp_path, monkeypatch):
    """Removing a profile deletes its folder, removes it from the list, and clears active session."""
    users_dir = tmp_path / "users"
    monkeypatch.setenv("VW_MCP_USERS_DIR", str(users_dir))
    with panel_client() as tc:
        html = tc.get("/").text
        assert "btnUwDeleteProfile" in html
        assert "/api/auth/delete" in html

        r1 = tc.post("/api/auth/register", json={"display_name": "Alice", "role": "Architect", "pin": "1234"})
        assert r1.status_code == 200
        uid_a = r1.json()["user"]["user_id"]

        r2 = tc.post("/api/auth/register", json={"display_name": "Bob", "role": "BIM Lead"})
        assert r2.status_code == 200
        uid_b = r2.json()["user"]["user_id"]
        assert (users_dir / uid_a / "profile.json").exists()
        assert (users_dir / uid_b / "profile.json").exists()

        # Delete inactive profile Alice -> Bob remains signed in
        d1 = tc.post("/api/auth/delete", json={"user_id": uid_a})
        assert d1.status_code == 200
        assert d1.json()["deleted"]["user_id"] == uid_a
        assert [u["user_id"] for u in d1.json()["users"]] == [uid_b]
        assert d1.json()["current_user"]["user_id"] == uid_b
        assert not (users_dir / uid_a).exists()

        # Delete currently signed-in profile Bob -> session cleared
        d2 = tc.post("/api/auth/delete", json={"user_id": uid_b})
        assert d2.status_code == 200
        assert d2.json()["users"] == []
        assert d2.json()["current_user"] is None
        assert not (users_dir / uid_b).exists()

        # Missing profile returns 404
        assert tc.post("/api/auth/delete", json={"user_id": "nonexistent"}).status_code == 404


def test_ffe_sheet_layer_snaps_blank_fields_and_room_design_layer_model(tmp_path):
    """FF&E picks up sheet-layer items/tags/snaps leaving missing fields blank; Room schedules read Design Layers."""
    import ast
    from pathlib import Path
    from vectorworks_mcp import client as client_mod
    from vectorworks_mcp.demo_bridge import DemoVWClient

    # Verify updated vw_runtime modules remain strictly Python 3.9 compatible
    rt_dir = Path(__file__).resolve().parents[2] / "vw_runtime"
    for fname in ("cmd_scene.py", "cmd_space.py"):
        ast.parse((rt_dir / fname).read_text(encoding="utf-8"), feature_version=(3, 9))

    prev = client_mod.get_client()
    demo = DemoVWClient(tmp_path / "sandbox")
    client_mod.set_client(demo)
    try:
        app = create_web_app(demo_mode=True, token=TEST_TOKEN)
        with TestClient(app, base_url=PANEL_BASE_URL, headers={"X-VW-Panel-Token": TEST_TOKEN}) as tc:
            html = tc.get("/").text
            for tok in ('id="ffeSheetSel"', 'id="btnFfeSnapAll"', 'id="btnFfeAddRow"', 'id="schDesignLayerSel"', "/api/ffe/snap-item"):
                assert tok in html

            # 1. FF&E load from Sheet Layer includes tags, placement_location, dimensions & preserves blanks
            r_ffe = tc.post("/api/ffe/load", json={"sheet_layer": "S-401 FF&E Plan", "auto_generate_codes": False})
            assert r_ffe.status_code == 200
            d_ffe = r_ffe.json()
            assert d_ffe["ok"] is True
            assert d_ffe["sheet_layer_used"] == "S-401 FF&E Plan"
            assert "S-401 FF&E Plan" in d_ffe["sheet_layers_available"]
            rows = d_ffe["schedule"]
            assert any(r["code"] == "" and r["item_name"] == "" and r["unit_cost"] is None for r in rows)
            assert any(r["tags"] and r["placement_location"] and r["dimensions"] for r in rows)

            # 2. Snap item captures base64 PNG data URL
            r_snap = tc.post("/api/ffe/snap-item", json={"uuid": "demo-ff-01"})
            assert r_snap.status_code == 200
            d_snap = r_snap.json()
            assert d_snap["ok"] is True
            assert d_snap["snap_b64"].startswith("data:image/png;base64,")

            # 3. Export CSV & XLSX with attached snap
            rows[0]["snap_b64"] = d_snap["snap_b64"]
            r_csv = tc.post("/api/ffe/export", json={"format": "csv", "ffe_data": d_ffe})
            assert r_csv.status_code == 200
            csv_txt = r_csv.text
            assert "Placement Location" in csv_txt and "Tags" in csv_txt and "Dimensions" in csv_txt and "Unit Price" in csv_txt

            r_xlsx = tc.post("/api/ffe/export", json={"format": "xlsx", "ffe_data": d_ffe, "template": "client_presentation"})
            assert r_xlsx.status_code == 200
            assert len(r_xlsx.content) > 1000

            # 4. Room Schedules (Spaces & Room Finishes) read strictly from Design Layers (Model)
            r_sp = tc.post("/api/schedules/load", json={"kind": "spaces", "layers": ["00-FP"]})
            assert r_sp.status_code == 200
            assert r_sp.json()["source_layer_kind"] == "design_layers"
            assert r_sp.json()["design_layers_scanned"] == ["00-FP"]

            r_fin = tc.post("/api/takeoff/room-finishes", json={"layers": ["00-FP"]})
            assert r_fin.status_code == 200
            assert r_fin.json()["source_layer_kind"] == "design_layers"
            assert r_fin.json()["design_layers_scanned"] == ["00-FP"]
    finally:
        client_mod.set_client(prev)


def test_staged_schedule_sync_and_boq_pricing_endpoints(tmp_path, monkeypatch):
    from vectorworks_mcp import client as client_mod
    from vectorworks_mcp.demo_bridge import DemoVWClient

    monkeypatch.setenv("VW_MCP_DRAFTS_DIR", str(tmp_path / "drafts"))
    prev = client_mod.get_client()
    client_mod.set_client(DemoVWClient())
    try:
        with panel_client() as tc:
            html = tc.get("/").text
            for tok in ("btnSchSyncVw", "schSyncModal", "schBoqBar", "markupColorInput", 'data-kind="boq"'):
                assert tok in html

            # 1. Staged Schedule -> VW Sync Preview & Apply
            sync_payload = {
                "kind": "ffe",
                "edits": [{
                    "row_label": "FF-01",
                    "source_kind": "sheet_layer",
                    "sheet_nums": ["A-201"],
                    "uuids": ["demo-ff-01"],
                    "old_code": "FF-01",
                    "old_name": "Custom Reception Desk",
                    "changes": {"code": "FF-09", "unit_cost": 15200.0, "dimensions": "3800×850×1050 mm"},
                }],
            }
            r_prev = tc.post("/api/schedules/sync-preview", json=sync_payload)
            assert r_prev.status_code == 200
            d_prev = r_prev.json()
            assert d_prev["ok"] is True
            assert d_prev["dry_run"] is True
            assert d_prev["actions_count"] == 2
            assert any("schedule-only" in w for w in d_prev["warnings"])

            r_app = tc.post("/api/schedules/sync-apply", json=sync_payload)
            assert r_app.status_code == 200
            assert r_app.json()["ok"] is True
            assert r_app.json()["applied_count"] == 2

            # 2. Bill of Quantities (BoQ) Takeoff & Pricing Export (.csv & .xlsx)
            r_boq = tc.post("/api/boq/load", json={})
            assert r_boq.status_code == 200
            d_boq = r_boq.json()
            assert d_boq["ok"] is True
            assert d_boq["item_count"] >= 10

            r_csv = tc.post("/api/boq/export", json={"format": "csv", "boq_data": d_boq})
            assert r_csv.status_code == 200
            assert "Billable Qty" in r_csv.text and "Line Total" in r_csv.text

            r_xlsx = tc.post("/api/boq/export", json={
                "format": "xlsx",
                "boq_data": d_boq,
                "currency": "€",
                "contingency_pct": 10.0,
                "overhead_pct": 5.0,
                "vat_pct": 21.0,
            })
            assert r_xlsx.status_code == 200
            assert len(r_xlsx.content) > 2000

            # 3. Import generated VW Report into Quantities + Save/Restore Schedule Draft
            assert "schMainSeg" in html and "schFixedActions" in html and "btnSchSaveDraft" in html and "btnSchAddRow" in html
            r_imp = tc.post("/api/boq/import-report", json={"name": "Room Finish Schedule"})
            assert r_imp.status_code == 200
            d_imp = r_imp.json()
            assert d_imp["ok"] is True
            assert d_imp["item_count"] >= 2

            r_save = tc.post("/api/drafts/schedules", json={
                "doc_name": "UnitTest_Project.vwx",
                "draft": {"boqData": d_boq, "spaces": [{"number": "M-01", "name": "Manual Room"}]},
            })
            assert r_save.status_code == 200
            assert r_save.json()["ok"] is True

            r_get = tc.get("/api/drafts/schedules?doc=UnitTest_Project.vwx")
            assert r_get.status_code == 200
            d_get = r_get.json()
            assert d_get["ok"] is True and d_get["exists"] is True
            assert d_get["draft"]["spaces"][0]["number"] == "M-01"
    finally:
        client_mod.set_client(prev)
