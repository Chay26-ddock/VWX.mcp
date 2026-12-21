"""End-to-end MCP server registration, schema, ImageContent, safety-rail, and v3.1 dispatch tests."""

from __future__ import annotations

import base64
import json

import pytest

from vectorworks_mcp.server import REGISTERED_TOOLS, mcp

EXPECTED_CORE = {
    "vw_ping",
    "vw_host_info",
    "vw_get_state",
    "vw_run_python",
    "vw_run_vectorscript",
    "vw_do_menu",
    "vw_undo",
    "vw_redo",
    "vw_set_tool",
    "vw_capture_viewport",
    "vw_set_view",
    "vw_set_render_mode",
    "vw_list_saved_views",
    "vw_restore_saved_view",
    "vw_set_viewport_auto_update",
    "vw_get_viewport_auto_update",
}

EXPECTED_DRAW = {
    "vw_draw_line",
    "vw_draw_rectangle",
    "vw_draw_circle",
    "vw_draw_rounded_rectangle",
    "vw_draw_oval",
    "vw_draw_arc",
    "vw_draw_polyline",
    "vw_create_text",
    "vw_create_locus",
    "vw_draw_wall",
    "vw_create_extrude",
    "vw_create_3d_poly",
    "vw_create_slab",
    "vw_place_symbol",
    "vw_draw_batch",
    "vw_shape_op",
    "vw_draw_dimensions",
    "vw_clone_detail",
}

EXPECTED_MODIFY = {
    "vw_select_objects",
    "vw_move_objects",
    "vw_rotate_objects",
    "vw_scale_objects",
    "vw_mirror_objects",
    "vw_duplicate_objects",
    "vw_delete_objects",
    "vw_group_objects",
    "vw_ungroup_objects",
    "vw_set_class",
    "vw_set_attributes",
    "vw_set_record_field",
    "vw_setup_layer",
    "vw_show_layer",
    "vw_move_layer_content",
    "vw_move_in_regions",
    "vw_copy_architecture",
}

EXPECTED_INSPECT = {
    "vw_list_layers",
    "vw_list_classes",
    "vw_list_symbols",
    "vw_get_selection",
    "vw_get_object_info",
    "vw_inventory",
    "vw_layer_census",
    "vw_read_window",
    "vw_find_labels",
    "vw_find_texts",
    "vw_count_symbols",
    "vw_furniture_inventory",
    "vw_list_records",
    "vw_drawing_stats",
    "vw_stats_history",
}

EXPECTED_ARCH_IO = {
    "vw_setup_class",
    "vw_reclass",
    "vw_reclass_map",
    "vw_class_by_colour",
    "vw_class_style",
    "vw_class_usage",
    "vw_class_style_audit",
    "vw_color_scan",
    "vw_text_census",
    "vw_replace_text",
    "vw_vp_list",
    "vw_vp_source",
    "vw_create_viewport",
    "vw_update_viewports",
    "vw_dim_style_diff",
    "vw_list_library_symbols",
    "vw_import_library_symbols",
    "vw_measure_symbols",
    "vw_import_dwg",
    "vw_purge_import",
    "vw_export_pdf",
    "vw_save_document",
}

EXPECTED_PLAN = {
    "vw_standards",
    "vw_setup_standard_classes",
    "vw_symbol_info",
    "vw_set_symbol_size",
    "vw_plan_list",
    "vw_plan_create",
    "vw_plan_add_door",
    "vw_plan_add_rows",
    "vw_plan_add_perimeter",
    "vw_plan_add_table_cluster",
    "vw_plan_remove_group",
    "vw_plan_summary",
    "vw_plan_check",
    "vw_plan_apply",
    "vw_plan_clear",
}

EXPECTED_WORKSHEET = {
    "vw_list_worksheets",
    "vw_read_worksheet",
    "vw_create_worksheet",
    "vw_set_worksheet_cells",
    "vw_create_schedule",
}

EXPECTED_SPACE = {"vw_list_spaces", "vw_create_space", "vw_set_space_fields"}
EXPECTED_OPENING = {"vw_list_openings", "vw_insert_opening", "vw_set_opening_fields"}
EXPECTED_EXPORT = {"vw_export_dwg", "vw_export_ifc", "vw_export_3d"}
EXPECTED_SPEC = {"vw_spec_check", "vw_spec_preview", "vw_spec_apply"}
EXPECTED_HEALTH = {"vw_health_check"}
EXPECTED_AI_ROUTER = {"vw_classify_complexity", "vw_ai_router_config", "vw_ai_draw"}
EXPECTED_MILLWORK = {"vw_inspect_millwork_3d", "vw_draw_millwork_section", "vw_section_from_3d"}

ALL_EXPECTED_TOOLS = (
    EXPECTED_CORE
    | EXPECTED_DRAW
    | EXPECTED_MODIFY
    | EXPECTED_INSPECT
    | EXPECTED_ARCH_IO
    | EXPECTED_PLAN
    | EXPECTED_WORKSHEET
    | EXPECTED_SPACE
    | EXPECTED_OPENING
    | EXPECTED_EXPORT
    | EXPECTED_SPEC
    | EXPECTED_HEALTH
    | EXPECTED_AI_ROUTER
    | EXPECTED_MILLWORK
)


@pytest.mark.asyncio
async def test_all_tools_resources_prompts_registered():
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert ALL_EXPECTED_TOOLS.issubset(tool_names)
    assert len(tool_names) == len(ALL_EXPECTED_TOOLS) == 127
    assert "vw_svg_export" not in tool_names  # removed per Ignore List
    assert set(REGISTERED_TOOLS.keys()) == tool_names

    # Every tool must have a valid JSON schema object with description
    for t in tools:
        assert t.description and len(t.description) > 10
        assert isinstance(t.input_schema, dict)
        assert t.input_schema.get("type") == "object"

    # Strict viewport requirement in vw_draw_dimensions schema
    dim_tool = next(t for t in tools if t.name == "vw_draw_dimensions")
    assert "viewport" in (dim_tool.input_schema.get("required") or [])

    resources = await mcp.list_resources()
    res_uris = {str(r.uri) for r in resources}
    assert {
        "vectorworks://state",
        "vectorworks://layers",
        "vectorworks://classes",
        "vectorworks://host",
    }.issubset(res_uris)

    prompts = await mcp.list_prompts()
    prompt_names = {p.name for p in prompts}
    assert {
        "vw_inspect_and_plan",
        "vw_nl_sfb_audit",
        "vw_clean_drawing",
        "vw_create_viewport_sheet",
        "vw_dim_viewport",
        "vw_export_sheets",
    }.issubset(prompt_names)


@pytest.mark.asyncio
async def test_capture_viewport_returns_image_content(wired_mock_bridge):
    srv, state = wired_mock_bridge
    fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    b64 = base64.b64encode(fake_png).decode("ascii")

    def handler(req):
        assert req["method"] == "capture_viewport"
        assert req["params"]["view"] == "right_iso"
        assert req["params"]["render_mode"] == "shaded"
        assert req["params"]["fit_to_objects"] is True
        return {
            "ok": True,
            "result": {
                "mime_type": "image/png",
                "size_bytes": len(fake_png),
                "base64": b64,
            },
        }

    state["handler"] = handler
    call_res = await mcp.call_tool(
        "vw_capture_viewport",
        {"view": "right_iso", "render_mode": "shaded", "fit_to_objects": True},
    )
    assert not call_res.is_error
    types = [c.type for c in call_res.content]
    assert types == ["text", "image"]
    meta = json.loads(call_res.content[0].text)
    assert meta["ok"] is True
    assert meta["size_bytes"] == len(fake_png)
    assert "base64" not in meta  # base64 moved into ImageContent, not duplicated in text
    img = call_res.content[1]
    assert img.data == b64
    assert getattr(img, "mime_type", getattr(img, "mimeType", None)) == "image/png"


@pytest.mark.asyncio
async def test_end_to_end_tool_dispatch_across_modules(wired_mock_bridge):
    srv, _state = wired_mock_bridge

    # Core native
    r_ping = REGISTERED_TOOLS["vw_ping"]()
    assert r_ping["ok"] is True and r_ping["pong"] is True

    r_host = REGISTERED_TOOLS["vw_host_info"]()
    assert r_host["ok"] is True and r_host["product_name"] == "Vectorworks 2026"

    # Viewport auto-update native methods
    r_set_au = REGISTERED_TOOLS["vw_set_viewport_auto_update"](
        enabled=True, interval_sec=45.0, sheet_layer="A-101", run_now=True
    )
    assert r_set_au["ok"] is True
    assert r_set_au["echo_method"] == "set_viewport_auto_update"
    assert r_set_au["echo_params"]["enabled"] is True
    assert r_set_au["echo_params"]["interval_sec"] == 45.0
    assert r_set_au["echo_params"]["run_now"] is True

    r_get_au = REGISTERED_TOOLS["vw_get_viewport_auto_update"]()
    assert r_get_au["ok"] is True
    assert r_get_au["echo_method"] == "get_viewport_auto_update"

    # v3.1 True geometry drawing & rich text
    r_circ = REGISTERED_TOOLS["vw_draw_circle"](cx=100, cy=200, radius=500, layer="00 Builders Plan")
    assert r_circ["ok"] is True and r_circ["echo_command"] == "draw_circle"
    assert r_circ["echo_args"]["radius"] == 500

    r_rrect = REGISTERED_TOOLS["vw_draw_rounded_rectangle"](
        cx=0, cy=0, width=1200, height=600, rx=50, angle=15.0
    )
    assert r_rrect["ok"] is True and r_rrect["echo_command"] == "draw_rounded_rectangle"
    assert r_rrect["echo_args"]["rx"] == 50

    r_arc = REGISTERED_TOOLS["vw_draw_arc"](
        cx=0, cy=0, radius=900, start_angle=0, sweep_angle=90
    )
    assert r_arc["ok"] is True and r_arc["echo_command"] == "draw_arc"
    assert r_arc["echo_args"]["sweep_angle"] == 90

    r_poly = REGISTERED_TOOLS["vw_draw_polyline"](
        points=[[0, 0], {"x": 1000, "y": 0, "type": "arc", "radius": 150}, [1000, 1000]],
        closed=False,
        fillet_radius=80.0,
    )
    assert r_poly["ok"] is True and r_poly["echo_command"] == "draw_polyline"
    assert r_poly["echo_args"]["fillet_radius"] == 80.0

    r_txt = REGISTERED_TOOLS["vw_create_text"](
        x=0, y=0, text="Conference Room", font="Arial", size=10, bold=True, h_align="center", wrap_width=1200
    )
    assert r_txt["ok"] is True and r_txt["echo_command"] == "create_text"
    assert r_txt["echo_args"]["bold"] is True and r_txt["echo_args"]["h_align"] == "center"

    # Strict annotation-space dimensions (rejects empty/whitespace & bool; accepts str & int index)
    r_dim_bad = REGISTERED_TOOLS["vw_draw_dimensions"](
        layer="A-101", viewport="   ", dims=[{"axis": "h", "a": 0, "b": 100, "at": 0, "lane": 50}]
    )
    assert r_dim_bad["ok"] is False and r_dim_bad["error"]["code"] == "invalid_params"

    r_dim_bool = REGISTERED_TOOLS["vw_draw_dimensions"](
        layer="A-101", viewport=True, dims=[{"axis": "h", "a": 0, "b": 100, "at": 0, "lane": 50}]
    )
    assert r_dim_bool["ok"] is False and r_dim_bool["error"]["code"] == "invalid_params"

    r_dim_idx = REGISTERED_TOOLS["vw_draw_dimensions"](
        layer="A-101", viewport=0, dims=[{"axis": "h", "a": 0, "b": 100, "at": 0, "lane": 50}]
    )
    assert r_dim_idx["ok"] is True and r_dim_idx["echo_args"]["viewport"] == 0

    r_dim = REGISTERED_TOOLS["vw_draw_dimensions"](
        layer="A-101",
        viewport="VP-Plan",
        dims=[{"kind": "chain", "axis": "h", "stops": [0, 1000, 3000], "at": 0, "lane": -400}],
        require_geometry=True,
        snap_tolerance=2.0,
    )
    assert r_dim["ok"] is True and r_dim["echo_command"] == "draw_dimensions"
    assert r_dim["echo_args"]["viewport"] == "VP-Plan"
    assert r_dim["echo_args"]["require_geometry"] is True
    assert r_dim["echo_args"]["snap_tolerance"] == 2.0

    # Rich create_viewport
    r_vp = REGISTERED_TOOLS["vw_create_viewport"](
        sheet_layer="A-101",
        scale=50,
        view="right_iso",
        render_mode="shaded",
        foreground_render_mode="hidden_line",
        drawing_number="1",
        drawing_title="3D Overview",
        auto_crop=True,
        crop_visible=False,
        detail_level="high",
        black_and_white=False,
    )
    assert r_vp["ok"] is True and r_vp["echo_command"] == "create_viewport"
    assert r_vp["echo_args"]["drawing_number"] == "1"
    assert r_vp["echo_args"]["foreground_render_mode"] == "hidden_line"
    assert r_vp["echo_args"]["auto_crop"] is True

    # Draw wall
    r_wall = REGISTERED_TOOLS["vw_draw_wall"](
        x1=0, y1=0, x2=5000, y2=0, thickness=200, height=2800, layer="00 Builders Plan"
    )
    assert r_wall["ok"] is True
    assert r_wall["echo_command"] == "draw_wall"
    assert r_wall["echo_args"]["thickness"] == 200
    assert srv.requests[-1]["params"]["wrap_undo"] is True

    # Inspect (read-only => wrap_undo=False)
    r_inv = REGISTERED_TOOLS["vw_inventory"](layers=["00 Furniture Plan"])
    assert r_inv["ok"] is True
    assert r_inv["echo_command"] == "inventory"
    assert srv.requests[-1]["params"]["wrap_undo"] is False

    # Modify
    r_move = REGISTERED_TOOLS["vw_move_objects"](uuids=["u1", "u2"], dx=100, dy=-50)
    assert r_move["ok"] is True
    assert r_move["echo_command"] == "move_objects"
    assert srv.requests[-1]["params"]["wrap_undo"] is True

    # Arch (dry_run=True default => wrap_undo=False)
    r_reclass = REGISTERED_TOOLS["vw_reclass"](mapping={"Old": "New"})
    assert r_reclass["ok"] is True
    assert r_reclass["echo_args"]["dry_run"] is True
    assert "dry run" in r_reclass["note"]
    assert srv.requests[-1]["params"]["wrap_undo"] is False

    # Native headless export_pdf (v3.2.0) + unknown-method upgrade hint
    r_pdf = REGISTERED_TOOLS["vw_export_pdf"](path="/tmp/test_sheet.pdf", layer="A-101", resolution=300)
    assert r_pdf["ok"] is True
    assert r_pdf["echo_method"] == "export_pdf"
    assert r_pdf["echo_params"]["layer"] == "A-101"
    assert r_pdf["echo_params"]["resolution"] == 300

    _state["handler"] = lambda req: (
        {"ok": False, "error": {"code": "unknown_method", "message": "Unknown method: export_pdf"}}
        if req.get("method") == "export_pdf"
        else {"ok": True, "result": {}}
    )
    r_pdf_old = REGISTERED_TOOLS["vw_export_pdf"](path="/tmp/test_sheet.pdf", layer="A-101")
    assert r_pdf_old["ok"] is False
    assert "Restart Vectorworks 2026" in r_pdf_old["error"]["hint"]
    _state["handler"] = None


def test_safety_rails_block_reserved_layer_and_unconfirmed_purge(wired_mock_bridge):
    srv, _state = wired_mock_bridge
    before = len(srv.requests)

    # Reserved layer blocked locally before touching VW
    r1 = REGISTERED_TOOLS["vw_draw_line"](x1=0, y1=0, x2=10, y2=10, layer="00 Existing Situation")
    assert r1["ok"] is False and r1["error"]["code"] == "reserved_layer"

    r2 = REGISTERED_TOOLS["vw_setup_layer"](name="00-existing_situation")
    assert r2["ok"] is False and r2["error"]["code"] == "reserved_layer"

    r3 = REGISTERED_TOOLS["vw_purge_import"](layers=["TempImport"], confirm=False)
    assert r3["ok"] is False and r3["error"]["code"] == "confirmation_required"

    r4 = REGISTERED_TOOLS["vw_draw_circle"](cx=0, cy=0, radius=-5)
    assert r4["ok"] is False and r4["error"]["code"] == "invalid_params"

    # None of those refused calls should have sent a TCP request
    assert len(srv.requests) == before


def test_end_to_end_offline_plan_and_live_apply_via_draw_batch(wired_mock_bridge):
    srv, _state = wired_mock_bridge

    # Measure symbol live -> auto-cached
    m_res = REGISTERED_TOOLS["vw_measure_symbols"](names=["Desk_A"])
    assert m_res["ok"] is True
    info = REGISTERED_TOOLS["vw_symbol_info"](names=["Desk_A"])
    assert info["symbols"]["Desk_A"]["w"] == 1600.0

    # Create offline plan
    p_res = REGISTERED_TOOLS["vw_plan_create"](
        room_points=[[0, 0], [8000, 0], [8000, 5000], [0, 5000]],
        unit_to_m=0.001,
        plan_id="room1",
        name="Studio 1",
    )
    assert p_res["ok"] is True
    assert p_res["room_area_m2"] == pytest.approx(40.0)

    # Add door + rows + check
    d_res = REGISTERED_TOOLS["vw_plan_add_door"](plan_id="room1", x=4000, y=0)
    assert d_res["ok"] is True

    r_res = REGISTERED_TOOLS["vw_plan_add_rows"](
        plan_id="room1", symbol="Desk_A", aisle=1200, wall_clearance=1000
    )
    assert r_res["ok"] is True and r_res["added"] > 0

    chk = REGISTERED_TOOLS["vw_plan_check"](plan_id="room1", turning_circle=True)
    assert chk["ok"] is True and chk["passed"] is True

    # Apply live via draw_batch in one undo step
    app = REGISTERED_TOOLS["vw_plan_apply"](
        plan_id="room1", floor="00", standard_classes=True
    )
    assert app["ok"] is True
    assert app["layer"] == "00 Furniture Plan"
    assert app["placed"] == r_res["added"]

    last_req = srv.requests[-1]
    assert last_req["method"] == "run_command"
    assert last_req["params"]["command"] == "draw_batch"
    assert last_req["params"]["wrap_undo"] is True
    batch_items = last_req["params"]["args"]["items"]
    assert len(batch_items) == r_res["added"]
    assert all(it["k"] == "symbol" and it["name"] == "Desk_A" for it in batch_items)
    assert all(it["class"] == "82 STANDARD FURNITURE-new furniture" for it in batch_items)

    # Re-applying without replace=True is refused
    dup = REGISTERED_TOOLS["vw_plan_apply"](plan_id="room1", floor="00", replace=False)
    assert dup["ok"] is False and dup["error"]["code"] == "already_applied"

    # Clear deletes previously placed UUIDs
    clr = REGISTERED_TOOLS["vw_plan_clear"](plan_id="room1")
    assert clr["ok"] is True
    assert srv.requests[-1]["params"]["command"] == "delete_objects"
    assert len(srv.requests[-1]["params"]["args"]["uuids"]) == r_res["added"]


# ------------------------------------------------------------------ Undo / redo


def test_undo_sends_undo_menu_steps_times(wired_mock_bridge):
    srv, state = wired_mock_bridge
    menus = []

    def handler(req):
        if req["method"] == "host_info":
            return {"ok": True, "result": {"doc_name": "Plan.vwx"}}
        if req["method"] == "do_menu":
            menus.append(req["params"]["name"])
            return {"ok": True, "result": {"name": req["params"]["name"], "return_code": 0}}
        raise AssertionError(req)

    state["handler"] = handler
    res = REGISTERED_TOOLS["vw_undo"](steps=3)
    assert res == {"ok": True, "action": "undo", "steps_done": 3, "document": "Plan.vwx"}
    assert menus == ["Undo", "Undo", "Undo"]

    menus.clear()
    res = REGISTERED_TOOLS["vw_redo"]()
    assert res["ok"] and res["action"] == "redo" and menus == ["Redo"]


def test_undo_refuses_without_drawing_and_bad_steps(wired_mock_bridge):
    srv, state = wired_mock_bridge
    calls = []

    def handler(req):
        calls.append(req["method"])
        return {"ok": True, "result": {"doc_name": ""}}

    state["handler"] = handler
    res = REGISTERED_TOOLS["vw_undo"]()
    assert res["ok"] is False and res["error"]["code"] == "no_document"
    assert calls == ["host_info"]  # never sent Undo

    for bad in (0, 21, -1):
        res = REGISTERED_TOOLS["vw_undo"](steps=bad)
        assert res["error"]["code"] == "invalid_params"


def test_undo_stops_and_reports_on_failure(wired_mock_bridge):
    srv, state = wired_mock_bridge
    n = {"menu": 0}

    def handler(req):
        if req["method"] == "host_info":
            return {"ok": True, "result": {"doc_name": "Plan.vwx"}}
        n["menu"] += 1
        if n["menu"] == 2:
            return {"ok": False, "error": {"code": "internal", "message": "menu failed", "traceback": ""}}
        return {"ok": True, "result": {"return_code": 0}}

    state["handler"] = handler
    res = REGISTERED_TOOLS["vw_undo"](steps=5)
    assert res["ok"] is False and res["steps_done"] == 1


# ------------------------------------------------------------------ HTTP host guard


def test_http_host_guard():
    from vectorworks_mcp.server import check_http_host

    for ok_host in ("127.0.0.1", "localhost", "::1", "[::1]"):
        check_http_host(ok_host, allow_remote=False)  # no exception
    for bad in ("0.0.0.0", "192.168.1.20", "::"):
        with pytest.raises(SystemExit) as exc:
            check_http_host(bad, allow_remote=False)
        assert "--allow-remote" in str(exc.value)
    check_http_host("0.0.0.0", allow_remote=True)  # allowed with a warning


def test_main_refuses_public_host_before_starting(monkeypatch):
    import vectorworks_mcp.server as srv_mod

    started = []
    monkeypatch.setattr(srv_mod.mcp, "run", lambda **kw: started.append(kw))
    with pytest.raises(SystemExit):
        srv_mod.main(["--transport", "streamable-http", "--host", "0.0.0.0"])
    assert started == []
    srv_mod.main(["--transport", "streamable-http", "--host", "127.0.0.1", "--port", "9999"])
    assert started == [{"transport": "streamable-http", "host": "127.0.0.1", "port": 9999}]


# ------------------------------------------------------------------ Worksheets


def test_worksheet_tools_send_expected_commands(wired_mock_bridge):
    srv, state = wired_mock_bridge
    seen = []

    def handler(req):
        p = req["params"]
        seen.append((p["command"], p.get("wrap_undo"), p["args"]))
        return {"ok": True, "result": {"ok_from": p["command"]}}

    state["handler"] = handler
    cols = [{"header": "Mark", "formula": "=N"}]
    assert REGISTERED_TOOLS["vw_create_schedule"]("Doors", "(PON='Door')", cols, title="Doors")["ok"]
    assert REGISTERED_TOOLS["vw_read_worksheet"]("Doors")["ok"]
    assert REGISTERED_TOOLS["vw_list_worksheets"]()["ok"]

    (c1, undo1, a1), (c2, undo2, a2), (c3, undo3, _) = seen
    assert (c1, undo1) == ("create_schedule", True) and a1["criteria"] == "(PON='Door')" and a1["columns"] == cols
    assert (c2, undo2) == ("read_worksheet", False) and a2["name"] == "Doors"
    assert (c3, undo3) == ("list_worksheets", False)


def test_space_tools_send_expected_commands(wired_mock_bridge):
    srv, state = wired_mock_bridge
    seen = []

    def handler(req):
        p = req["params"]
        seen.append((p["command"], p.get("wrap_undo"), p["args"]))
        return {"ok": True, "result": {"ok_from": p["command"]}}

    state["handler"] = handler
    pts = [[0, 0], [3000, 0], [3000, 2500]]
    assert REGISTERED_TOOLS["vw_create_space"](pts, name="Kitchen", number="0.01", layer="GF")["ok"]
    assert REGISTERED_TOOLS["vw_set_space_fields"](["u1"], fields={"Occupancy": "4"})["ok"]
    assert REGISTERED_TOOLS["vw_list_spaces"](layer="GF")["ok"]

    (c1, undo1, a1), (c2, undo2, a2), (c3, undo3, a3) = seen
    assert (c1, undo1) == ("create_space", True) and a1["points"] == pts and a1["number"] == "0.01"
    assert (c2, undo2) == ("set_space_fields", True) and a2["fields"] == {"Occupancy": "4"}
    assert (c3, undo3) == ("list_spaces", False) and a3 == {"layer": "GF", "include_fields": []}


def test_opening_tools_send_expected_requests(wired_mock_bridge):
    srv, state = wired_mock_bridge
    seen = []

    def handler(req):
        seen.append((req["method"], req["params"]))
        if req["method"] == "insert_opening":
            return {"ok": True, "result": {"uuid": "new", "kind": "door"}}
        return {"ok": True, "result": {"ok_from": req["params"].get("command")}}

    state["handler"] = handler
    res = REGISTERED_TOOLS["vw_insert_opening"]("door", "w1", 1500, width=1000, id_label="D01")
    assert res["ok"] and res["uuid"] == "new"
    assert REGISTERED_TOOLS["vw_set_opening_fields"](["u1"], height=2100)["ok"]
    assert REGISTERED_TOOLS["vw_list_openings"](kind="window")["ok"]

    (m1, p1), (m2, p2), (m3, p3) = seen
    assert m1 == "insert_opening" and p1["undo_name"] == "MCP: insert door"
    assert p1["args"] == {"kind": "door", "wall_uuid": "w1", "offset": 1500, "width": 1000, "id_label": "D01",
                          "elevation": 0.0, "flip": False, "right_side": False, "fields": {}}
    assert m2 == "edit_openings" and p2["undo_name"] == "MCP: edit doors/windows"
    assert p2["args"] == {"uuids": ["u1"], "height": 2100, "fields": {}}
    assert m3 == "run_command" and p3["command"] == "list_openings" and p3["args"]["kind"] == "window"


def test_set_opening_fields_falls_back_on_old_plugin(wired_mock_bridge):
    srv, state = wired_mock_bridge
    seen = []

    def handler(req):
        seen.append((req["method"], req["params"]))
        if req["method"] == "edit_openings":
            return {"ok": False, "error": {"code": "invalid_params", "message": "Unknown method: edit_openings"}}
        return {"ok": True, "result": {"count": 1}}

    state["handler"] = handler
    res = REGISTERED_TOOLS["vw_set_opening_fields"](["u1"], id_label="D02")
    assert res["ok"] and res["count"] == 1 and "older than 3.7.0" in res["hint"]
    (m1, _), (m2, p2) = seen
    assert m1 == "edit_openings"
    assert m2 == "run_command" and p2["command"] == "set_opening_fields" and p2["wrap_undo"] is True
    assert p2["args"]["id_label"] == "D02"


def test_insert_opening_hints_restart_on_old_plugin(wired_mock_bridge):
    srv, state = wired_mock_bridge
    state["handler"] = lambda req: {
        "ok": False, "error": {"code": "invalid_params", "message": "Unknown method: insert_opening"}
    }
    res = REGISTERED_TOOLS["vw_insert_opening"]("window", "w1", 500)
    assert res["ok"] is False and "restart Vectorworks" in res["hint"]


def test_export_tools_send_expected_requests(wired_mock_bridge):
    srv, state = wired_mock_bridge
    seen = []

    def handler(req):
        seen.append((req["method"], req["params"]))
        return {"ok": True, "result": {"path": req["params"].get("path") or req["params"]["args"]["path"]}}

    state["handler"] = handler
    assert REGISTERED_TOOLS["vw_export_dwg"]("/tmp/a.dwg", layer="SH-01")["ok"]
    assert REGISTERED_TOOLS["vw_export_dwg"]("/tmp/a.dxf", version="R12", selected_only=True,
                                             classes_as_layers=False)["ok"]
    assert REGISTERED_TOOLS["vw_export_ifc"]("/tmp/m.ifc")["path"] == "/tmp/m.ifc"
    assert REGISTERED_TOOLS["vw_export_3d"]("/tmp/m.stl", "stl", scope="selected")["ok"]

    (m1, p1), (m2, p2), (m3, p3), (m4, p4) = seen
    assert m1 == "export_dwg" and p1 == {"path": "/tmp/a.dwg", "version": "2018", "layer": "SH-01",
                                         "selected_only": False}
    assert m2 == "export_dwg" and p2 == {"path": "/tmp/a.dxf", "version": "R12", "selected_only": True,
                                         "classes_as_layers": False}
    assert m3 == "export_ifc" and p3 == {"path": "/tmp/m.ifc"}
    assert m4 == "run_command" and p4["command"] == "export_3d" and p4["wrap_undo"] is False
    assert p4["args"] == {"path": "/tmp/m.stl", "format": "stl", "solids_as_surfaces": False, "scope": "selected",
                          "quality": 50, "binary": True}


def test_export_tools_hint_restart_on_old_plugin(wired_mock_bridge):
    srv, state = wired_mock_bridge
    state["handler"] = lambda req: {
        "ok": False, "error": {"code": "invalid_params", "message": "Unknown method: " + req["method"]}
    }
    for res in (REGISTERED_TOOLS["vw_export_dwg"]("/tmp/a.dwg"), REGISTERED_TOOLS["vw_export_ifc"]("/tmp/a.ifc")):
        assert res["ok"] is False and "older than 3.8.0" in res["hint"] and "Cmd+Q" in res["hint"]


def test_export_ifc_passes_needs_setup_error_through(wired_mock_bridge):
    srv, state = wired_mock_bridge
    state["handler"] = lambda req: {
        "ok": False, "error": {"code": "needs_setup", "message": "run File > Export > Export IFC Project..."}
    }
    res = REGISTERED_TOOLS["vw_export_ifc"]("/tmp/a.ifc")
    assert res["ok"] is False and res["error"]["code"] == "needs_setup" and "hint" not in res


CTX = {"unit_mm": 1.0, "layers": ["Plan"], "classes": ["Furniture"], "symbols": ["Chair"], "hatches": ["22 Concrete"],
       "text_styles": [], "wall_styles": [], "wall_style_widths": {}}
ROOM = {"units": "mm", "layer": "Plan", "elements": [
    {"id": "w1", "kind": "wall", "p1": [0, 0], "p2": [4000, 0], "thickness": 100},
    {"id": "d1", "kind": "door", "wall": "w1", "offset": 1000, "width": 900},
    {"id": "t", "kind": "circle", "center": [2000, 1500], "radius": 600, "class": "Furniture"},
]}


def test_spec_apply_draws_then_inserts_doors(wired_mock_bridge):
    srv, state = wired_mock_bridge
    seen = []

    def handler(req):
        seen.append((req["method"], req["params"]))
        if req["method"] == "run_command" and req["params"]["command"] == "spec_context":
            return {"ok": True, "result": CTX}
        if req["method"] == "run_command":
            ids = {el["id"]: "uuid-" + el["id"] for el in req["params"]["args"]["elements"]}
            return {"ok": True, "result": {"ids": ids, "errors": [], "made": len(ids)}}
        return {"ok": True, "result": {"uuid": "uuid-door"}}

    state["handler"] = handler
    res = REGISTERED_TOOLS["vw_spec_apply"](ROOM)
    assert res["ok"] and res["undo_steps"] == 2
    assert res["ids"] == {"w1": "uuid-w1", "t": "uuid-t", "d1": "uuid-door"}
    (_, ctx), (m2, p2), (m3, p3) = seen
    assert p2["command"] == "apply_spec" and p2["wrap_undo"] is True
    assert [el["id"] for el in p2["args"]["elements"]] == ["w1", "t"]
    assert m3 == "insert_opening" and p3["args"]["wall_uuid"] == "uuid-w1" and p3["args"]["offset"] == 1000


def test_spec_apply_reports_draw_warnings(wired_mock_bridge):
    srv, state = wired_mock_bridge

    def handler(req):
        if req["params"].get("command") == "spec_context":
            return {"ok": True, "result": CTX}
        if req["method"] == "run_command":
            ids = {el["id"]: "uuid-" + el["id"] for el in req["params"]["args"]["elements"]}
            items = [{"id": "w1", "kind": "wall", "uuid": "uuid-w1", "warnings": ["w1: the wall is 100 thick, not 40"]},
                     {"id": "t", "kind": "circle", "uuid": "uuid-t"}]
            return {"ok": True, "result": {"ids": ids, "errors": [], "items": items, "made": len(ids)}}
        return {"ok": True, "result": {"uuid": "uuid-door"}}

    state["handler"] = handler
    res = REGISTERED_TOOLS["vw_spec_apply"](ROOM)
    assert res["ok"] and res["draw_warnings"] == [
        {"id": "w1", "kind": "wall", "warnings": ["w1: the wall is 100 thick, not 40"]}]


def test_spec_apply_refuses_spec_with_errors(wired_mock_bridge):
    srv, state = wired_mock_bridge
    seen = []

    def handler(req):
        seen.append(req["params"].get("command"))
        return {"ok": True, "result": CTX}

    state["handler"] = handler
    bad = {"units": "mm", "layer": "Plan", "elements": [
        {"id": "p", "kind": "poly", "closed": True, "points": [[0, 0], [600, 0], [600, 400], [0, 400]]}]}
    res = REGISTERED_TOOLS["vw_spec_apply"](bad)
    assert res["ok"] is False and res["drawn"] is False
    assert res["errors"][0]["code"] == "poly_imitates_rect"
    assert seen == ["spec_context"]  # nothing was drawn


def test_spec_check_offline_and_preview(tmp_path):
    res = REGISTERED_TOOLS["vw_spec_check"](ROOM, use_drawing=False)
    assert res["ok_to_apply"] is True and res["counts"] == {"wall": 1, "door": 1, "circle": 1}
    assert any(w["code"] == "not_checked_against_drawing" for w in res["warnings"])
    out = tmp_path / "p.svg"
    prev = REGISTERED_TOOLS["vw_spec_preview"](ROOM, path=str(out), use_drawing=False)
    assert prev["ok"] and out.read_text().startswith("<svg")
    assert REGISTERED_TOOLS["vw_spec_preview"](ROOM, path=str(tmp_path / "p.png"), use_drawing=False)["ok"] is False
