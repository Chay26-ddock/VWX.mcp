"""Unit tests for the TCP NDJSON wire client (`vectorworks_mcp.client`)."""

from __future__ import annotations

import socket
import time

import pytest

from vectorworks_mcp.client import (
    VWClient,
    VWConnectionError,
    VWProtocolError,
    VWRemoteError,
    VWTimeoutError,
)


def test_ping_and_wire_framing(mock_bridge_factory):
    def handler(req):
        assert req["method"] == "ping"
        assert isinstance(req["id"], str) and len(req["id"]) > 0
        assert req["timeout_ms"] == 5000
        return {"ok": True, "result": {"pong": True, "protocol_version": "3.0.0"}}

    srv = mock_bridge_factory(handler)
    client = VWClient(host=srv.host, port=srv.port, timeout_s=5.0)
    res = client.call_native("ping", timeout_ms=5000)
    assert res == {"pong": True, "protocol_version": "3.0.0"}
    assert len(srv.requests) == 1


def test_busy_retry_succeeds_after_transient_busy(mock_bridge_factory):
    attempts = {"n": 0}

    def handler(req):
        attempts["n"] += 1
        if attempts["n"] <= 2:
            return {
                "ok": False,
                "error": {"code": "busy", "message": "modal dialog active", "traceback": ""},
            }
        return {"ok": True, "result": {"recovered": True, "attempt": attempts["n"]}}

    srv = mock_bridge_factory(handler)
    client = VWClient(host=srv.host, port=srv.port, busy_retries=3, busy_backoff_s=0.01)
    res = client.call_native("host_info")
    assert res == {"recovered": True, "attempt": 3}
    assert attempts["n"] == 3


def test_busy_retry_exhausted_raises_remote_error(mock_bridge_factory):
    attempts = {"n": 0}

    def handler(req):
        attempts["n"] += 1
        return {
            "ok": False,
            "error": {"code": "busy", "message": "still modal", "traceback": ""},
        }

    srv = mock_bridge_factory(handler)
    client = VWClient(host=srv.host, port=srv.port, busy_retries=2, busy_backoff_s=0.01)
    with pytest.raises(VWRemoteError) as exc_info:
        client.call_native("host_info")
    assert exc_info.value.code == "busy"
    assert "modal dialog" in exc_info.value.hint.lower()
    assert attempts["n"] == 3  # 1 initial + 2 retries


def test_remote_timeout_maps_to_timeout_error(mock_bridge_factory):
    def handler(req):
        return {
            "ok": False,
            "error": {"code": "timeout", "message": "main thread did not respond in 500ms", "traceback": ""},
        }

    srv = mock_bridge_factory(handler)
    client = VWClient(host=srv.host, port=srv.port)
    with pytest.raises(VWTimeoutError) as exc_info:
        client.call_native("host_info", timeout_ms=500)
    assert exc_info.value.code == "timeout"


def test_connection_refused_has_actionable_diagnostics():
    # Find an unused ephemeral port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        unused_port = s.getsockname()[1]

    client = VWClient(host="127.0.0.1", port=unused_port, timeout_s=1.0)
    with pytest.raises(VWConnectionError) as exc_info:
        client.call_native("ping")
    assert exc_info.value.code == "connection_refused"
    assert "Vectorworks 2026" in exc_info.value.hint
    assert "VectorworksMCP.vwlibrary" in exc_info.value.hint


def test_malformed_json_raises_protocol_error(mock_bridge_factory):
    srv = mock_bridge_factory(lambda req: b"{not valid json\n")
    client = VWClient(host=srv.host, port=srv.port)
    with pytest.raises(VWProtocolError) as exc_info:
        client.call_native("ping")
    assert exc_info.value.code == "invalid_json"


def test_empty_eof_raises_protocol_error(mock_bridge_factory):
    srv = mock_bridge_factory(lambda req: None)
    client = VWClient(host=srv.host, port=srv.port)
    with pytest.raises(VWProtocolError) as exc_info:
        client.call_native("ping")
    assert exc_info.value.code == "empty_response"


def test_large_payload_frame_handling(mock_bridge_factory):
    big_blob = "A" * (2 * 1024 * 1024)  # 2 MB payload

    def handler(req):
        return {"ok": True, "result": {"size": len(big_blob), "blob": big_blob}}

    srv = mock_bridge_factory(handler)
    client = VWClient(host=srv.host, port=srv.port)
    res = client.call_native("capture_viewport")
    assert res["size"] == len(big_blob)
    assert len(res["blob"]) == len(big_blob)


def test_frame_limit_enforced(mock_bridge_factory):
    srv = mock_bridge_factory(lambda req: {"ok": True, "result": {"data": "x" * 2048}})
    client = VWClient(host=srv.host, port=srv.port, max_frame_bytes=512)
    with pytest.raises(VWProtocolError) as exc_info:
        client.call_native("ping")
    assert exc_info.value.code == "frame_too_large"


def test_run_command_helper_passes_undo_and_strips_nones(mock_bridge_factory):
    def handler(req):
        assert req["method"] == "run_command"
        p = req["params"]
        assert p["command"] == "draw_line"
        assert p["wrap_undo"] is True
        assert p["undo_name"] == "AI: Line"
        assert p["args"] == {"x1": 0, "y1": 0, "x2": 100, "y2": 0}
        return {"ok": True, "result": {"uuid": "abc-123"}}

    srv = mock_bridge_factory(handler)
    client = VWClient(host=srv.host, port=srv.port)
    res = client.run_command(
        "draw_line",
        args={"x1": 0, "y1": 0, "x2": 100, "y2": 0, "layer": None},
        undo_name="AI: Line",
        wrap_undo=True,
    )
    assert res == {"uuid": "abc-123"}


def test_no_document_error_has_hint_and_is_not_retried(mock_bridge_factory):
    attempts = {"n": 0}

    def handler(req):
        attempts["n"] += 1
        return {
            "ok": False,
            "error": {
                "code": "no_document",
                "message": "No drawing is open in Vectorworks. Open or create a drawing, then try again.",
                "traceback": "",
            },
        }

    srv = mock_bridge_factory(handler)
    client = VWClient(host=srv.host, port=srv.port, busy_retries=2, busy_backoff_s=0.01)
    with pytest.raises(VWRemoteError) as exc_info:
        client.call_native("run_command", {"command": "get_state"})
    assert exc_info.value.code == "no_document"
    assert "open or create a drawing" in exc_info.value.hint.lower()
    assert attempts["n"] == 1
