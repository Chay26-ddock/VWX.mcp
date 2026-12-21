"""Tests for the model health check (vectorworks_mcp.health, the vw_health_check tool and the
panel routes), on synthetic `health_facts` output. No Vectorworks needed."""

from __future__ import annotations

import json

import pytest

from vectorworks_mcp import health
from vectorworks_mcp.tools import health_tools

MM = {"unit_to_mm": 1.0, "unit_to_m": 0.001, "length_mark": "mm"}
CLS = "22 INNER WALL-metalstud"
FF = "82 STANDARD FURNITURE-new furniture"


def obj(u, t=3, bb=(0, 0, 100, 100), l="00-Furniture Plan", c=FF, **kw):
    return {"u": u, "t": t, "l": l, "c": c, "bb": list(bb), **kw}


def wall(u, p1, p2, th=100, l="00-Builders plan"):
    x0, x1 = sorted((p1[0], p2[0]))
    y0, y1 = sorted((p1[1], p2[1]))
    return obj(u, 68, (x0 - th / 2, y0 - th / 2, x1 + th / 2, y1 + th / 2), l=l, c=CLS, p1=list(p1), p2=list(p2), th=th)


def facts(objects, **kw):
    out = {"doc": {"file": "Test.vwx", "user_origin": [0, 0]}, "units": MM,
           "layers": [{"name": "00-Builders plan", "kind": "design", "count": 1},
                      {"name": "00-Furniture Plan", "kind": "design", "count": 1}],
           "classes": [], "objects": objects, "symbol_use": {}, "resources": {}, "truncated": False}
    out.update(kw)
    return out


def codes(report):
    return {f["code"] for f in report["findings"]}


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("VW_MCP_DATA_DIR", str(tmp_path))
    return tmp_path


def test_clean_drawing_scores_100():
    r = health.analyse(facts([obj("a"), obj("b", bb=(500, 0, 600, 100))]))
    assert r["overall"] == 100 and r["findings"] == []
    assert set(r["categories"]) == set(health.CATEGORIES)


def test_far_from_origin_and_far_user_origin():
    r = health.analyse(facts([obj("far", bb=(2_000_000, 0, 2_000_100, 100))],
                             doc={"file": "x", "user_origin": [5_000_000, 0]}))
    f = next(f for f in r["findings"] if f["code"] == "far_from_origin")
    assert f["severity"] == "error" and f["uuids"] == ["far"]
    assert "user_origin_far" in codes(r)
    assert r["categories"]["spatial"]["light"] != "green"


def test_overlapping_spaces_and_broken_space():
    a = obj("s1", 86, (0, 0, 4000, 4000), n="Space", pts=[[0, 0], [4000, 0], [4000, 4000], [0, 4000]])
    b = obj("s2", 86, (2000, 0, 6000, 4000), n="Space", pts=[[2000, 0], [6000, 0], [6000, 4000], [2000, 4000]])
    bow = obj("s3", 86, (0, 10000, 1000, 11000), n="Space",
              pts=[[0, 10000], [1000, 11000], [1000, 10000], [0, 11000]])
    r = health.analyse(facts([a, b, bow]))
    ov = next(f for f in r["findings"] if f["code"] == "space_overlap")
    assert sorted(ov["uuids"]) == ["s1", "s2"] and 7.5 < ov["overlap_m2"] < 8.5
    assert "space_self_intersects" in codes(r)


def test_spaces_touching_do_not_overlap():
    a = obj("s1", 86, (0, 0, 4000, 4000), n="Space", pts=[[0, 0], [4000, 0], [4000, 4000], [0, 4000]])
    b = obj("s2", 86, (4000, 0, 8000, 4000), n="Space", pts=[[4000, 0], [8000, 0], [8000, 4000], [4000, 4000]])
    assert "space_overlap" not in codes(health.analyse(facts([a, b])))


def test_geometry_zero_size_short_wall_and_duplicates():
    objs = [obj("z", bb=(10, 10, 10, 10)), obj("txt", 10, (5, 5, 5, 5)),
            wall("short", (0, 0), (3, 0)),
            obj("d1", 15, (0, 0, 600, 600), s="Chair"), obj("d2", 15, (0, 0, 600, 600), s="Chair"),
            obj("d3", 15, (0, 0, 600, 600), s="Chair"), obj("other", 15, (0, 0, 600, 600), s="Table")]
    r = health.analyse(facts(objs))
    zero = next(f for f in r["findings"] if f["code"] == "zero_size")
    assert zero["uuids"] == ["z"]  # text has no size by nature
    assert "short_walls" in codes(r)
    dup = next(f for f in r["findings"] if f["code"] == "duplicates")
    assert dup["uuids"] == ["d2", "d3"] and dup["sets"] == 1


def test_openings_and_wall_joins():
    w1 = wall("w1", (0, 0), (5000, 0))
    w2 = wall("gap", (2500, 80), (2500, 3000))          # stops 30 mm short of w1's face (50)
    w3 = wall("face", (4000, 50), (4000, 3000))         # butts exactly against w1's face
    w4 = wall("joined", (1000, 0), (1000, 3000))        # ends on w1's centre line: joined
    w5 = wall("other", (6000, -50), (6000, -3000), l="00-Furniture Plan")
    w6 = wall("w6", (5950, 0), (9000, 0))
    door = obj("door", 86, (100, -50, 1000, 50), n="Door", w=None, l="00-Builders plan")
    inwall = obj("door2", 86, (2000, -50, 2900, 50), n="Door", w="w1", l="00-Builders plan")
    r = health.analyse(facts([w1, w2, w3, w4, w5, w6, door, inwall]))
    by = {f["code"]: f for f in r["findings"]}
    assert by["opening_not_in_wall"]["uuids"] == ["door"]
    assert by["wall_gap"]["uuids"] == ["gap"] and "30" in by["wall_gap"]["detail"]
    assert "face" in by["wall_butts_face"]["uuids"]
    assert "joined" not in by["wall_butts_face"]["uuids"] and "joined" not in by["wall_gap"]["uuids"]
    assert "other" in by["wall_other_layer"]["uuids"]
    assert "walls_split_layers" in by


def test_identical_groups_suggest_a_symbol():
    groups = [obj("g%d" % i, 11, (i * 3000, 0, i * 3000 + 1600, 4800), sig="abc", k=12) for i in range(4)]
    r = health.analyse(facts(groups))
    f = next(f for f in r["findings"] if f["code"] == "groups_could_be_symbol")
    assert f["severity"] == "info" and f["count"] == 4


def test_naming_class_none_and_layers():
    objs = [obj("n", c="None"), obj("bad", c="Furniture"), obj("ok", c=FF), obj("ex", c="Dimension")]
    f = facts(objs, layers=[{"name": "00-Furniture Plan", "kind": "design", "count": 4},
                            {"name": "Design Layer-1", "kind": "design", "count": 0}])
    r = health.analyse(f)
    by = {x["code"]: x for x in r["findings"]}
    assert by["class_none"]["uuids"] == ["n"]
    assert by["class_naming"]["names"] == ["Furniture"]
    assert by["layer_naming"]["names"] == ["Design Layer-1"]


def test_schedules_completeness_marks_and_placeholders():
    d1 = obj("d1", 86, (0, 0, 900, 100), n="Door", w="w", f={"IDLabel": "D01"})
    d2 = obj("d2", 86, (0, 0, 900, 100), n="Door", w="w", f={"IDLabel": "D01", "FireRating": "TBD"})
    sp = obj("s", 86, (0, 0, 3000, 2000), n="Space", pts=[[0, 0], [3000, 0], [3000, 2000], [0, 2000]],
             f={"Number": "1.01", "11_Name": "Office"})
    r = health.analyse(facts([d1, d2, sp]))
    doors = next(s for s in r["schedules"] if s["id"] == "doors")
    assert doors["count"] == 2 and doors["columns"][0] == "Mark"
    assert doors["rows"][0]["cells"]["Mark"] == "D01" and doors["rows"][0]["cells"]["Size (mm)"] == "900 × 100"
    dup = next(f for f in r["findings"] if f["code"] == "duplicate_marks")
    assert dup["marks"] == ["D01"] and sorted(dup["uuids"]) == ["d1", "d2"]
    ph = next(f for f in r["findings"] if f["code"] == "placeholder_values")
    assert ph["uuids"] == ["d2"]
    rooms = next(s for s in r["schedules"] if s["id"] == "rooms")
    assert rooms["rows"][0]["cells"]["Net area (m²)"] == "6.00"


def test_file_unused_symbols_and_near_duplicates():
    f = facts([obj("a")], symbol_use={"Chair": 3},
              resources={"symbols": ["Chair", "Old Desk"], "textures": ["Oak_Veneer", "Oak_Veneer (1)", "Oak_Veneer_Copy", "Steel"]})
    r = health.analyse(f)
    by = {x["code"]: x for x in r["findings"]}
    assert by["unused_symbols"]["names"] == ["Old Desk"]
    assert by["near_duplicate_textures"]["sets"] == [["Oak_Veneer", "Oak_Veneer (1)", "Oak_Veneer_Copy"]]


def test_profile_override_merges_and_lists_replace(tmp_path, data_dir):
    (data_dir / "health-profile.json").write_text(json.dumps(
        {"thresholds": {"far_from_origin_m": 10}, "schedules": []}), encoding="utf-8")
    prof = health.load_profile()
    assert prof["thresholds"]["far_from_origin_m"] == 10 and prof["thresholds"]["short_mm"] == 5
    assert prof["schedules"] == [] and len(prof["_sources"]) == 2
    r = health.analyse(facts([obj("x", bb=(20_000, 0, 20_100, 100))]), prof)
    assert "far_from_origin" in codes(r) and r["schedules"] == []


def test_wanted_fields_come_from_the_profile():
    names = health.wanted_fields(health.load_profile())
    assert "IDLabel" in names and "Number" in names


def test_snapshots_report_change(data_dir):
    r1 = health.analyse(facts([obj("z", bb=(1, 1, 1, 1))]))
    assert health.save_snapshot(r1) == {"previous": None}
    r2 = health.analyse(facts([obj("a")]))
    d = health.save_snapshot(r2)
    assert d["errors_delta"] == -1 and d["fixed_codes"] == ["zero_size"] and d["overall_delta"] > 0
    assert len(health.history("Test.vwx")) == 2


def test_html_report_escapes_text():
    r = health.analyse(facts([obj("n", c="None")], doc={"file": "<b>x</b>", "user_origin": [0, 0]}))
    out = health.to_html(r)
    assert "<b>x</b>" not in out and "&lt;b&gt;x&lt;/b&gt;" in out and "Findings" in out


def test_tool_runs_check_and_trims(monkeypatch):
    calls = []

    def fake(cmd, args=None, **kw):
        calls.append((cmd, args, kw))
        return {"ok": True, **facts([obj("n%d" % i, c="None", bb=(i * 200, 0, i * 200 + 100, 100)) for i in range(3)]
                                    + [obj("z", bb=(1, 1, 1, 1))])}

    monkeypatch.setattr(health_tools, "safe_command", fake)
    tools = health_tools.register(type("M", (), {"tool": lambda self: (lambda f: f)})())
    res = tools["vw_health_check"](max_findings=1, report_html=True)
    assert res["ok"] and len(res["findings"]) == 1 and res["findings_omitted"] == 1
    assert calls[0][0] == "health_facts" and calls[0][2]["wrap_undo"] is False
    assert "IDLabel" in calls[0][1]["fields"]
    assert all("rows" not in s for s in res["schedules"])
    assert res["report_path"].endswith(".html")


def test_tool_passes_bridge_errors_through(monkeypatch):
    monkeypatch.setattr(health_tools, "safe_command",
                        lambda *a, **k: {"ok": False, "error": {"code": "no_document", "message": "no drawing"}})
    res = health_tools.run_health_check()
    assert res["ok"] is False and res["error"]["code"] == "no_document"


def test_panel_routes(monkeypatch):
    from test_web_ui import panel_client  # noqa: PLC0415

    from vectorworks_mcp import web_ui

    monkeypatch.setattr(health_tools, "safe_command",
                        lambda *a, **k: {"ok": True, **facts([obj("n", c="None")])})
    sel = []
    monkeypatch.setattr(web_ui, "safe_command", lambda cmd, args, **k: sel.append((cmd, args)) or {"ok": True})
    monkeypatch.setattr(web_ui, "safe_native", lambda m, p, **k: sel.append((m, p)) or {"ok": True})
    web_ui._LAST_HEALTH.clear()
    with panel_client() as tc:
        assert tc.post("/api/health/report", json={}).status_code == 400
        res = tc.post("/api/health", json={}).json()
        assert res["ok"] and res["findings"][0]["code"] == "class_none" and res["history"]
        assert "Model Health" in tc.get("/").text
        out = tc.post("/api/health/select", json={"uuids": ["n"], "zoom": True}).json()
        assert out["ok"] and out["zoomed"]
        assert sel == [("select_objects", {"uuids": ["n"], "add": False}),
                       ("do_menu", {"name": "Fit To Objects", "chunk_index": 0})]
        assert tc.post("/api/health/select", json={"uuids": []}).status_code == 400
        rep = tc.post("/api/health/report", json={})
        assert rep.status_code == 200 and "Model health" in rep.text


def test_name_based_findings_count_their_names():
    r = health.analyse(facts([obj("a")], symbol_use={}, resources={"symbols": ["A", "B", "C"]}))
    assert next(f for f in r["findings"] if f["code"] == "unused_symbols")["count"] == 3


def test_wall_ends_inside_a_wall_and_stubs_are_not_gaps():
    w1 = wall("w1", (0, 0), (5000, 0))
    inside = wall("inside", (2500, 25), (2500, 3000))   # ends inside w1 (half thickness 50): joined-ish
    stub = wall("stub", (4000, 2), (4003, 2))
    r = health.analyse(facts([w1, inside, stub]))
    by = {f["code"]: f for f in r["findings"]}
    assert "wall_gap" not in by and by["short_walls"]["uuids"] == ["stub"]


def test_titles_use_the_singular_for_one():
    r = health.analyse(facts([obj("n", c="None"), wall("s", (0, 0), (2, 0))]))
    titles = {f["code"]: f["title"] for f in r["findings"]}
    assert titles["class_none"].startswith("1 object in") and titles["short_walls"].startswith("1 wall shorter")
