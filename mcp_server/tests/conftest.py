"""Shared pytest fixtures including a real local loopback TCP NDJSON mock bridge."""

from __future__ import annotations

import json
import socket
import threading
import time
from typing import Any, Callable

import pytest

from vectorworks_mcp.client import VWClient, set_client


class MockBridgeServer:
    """In-process loopback TCP NDJSON server implementing the v3.0.0 wire protocol."""

    def __init__(self, handler: Callable[[dict[str, Any]], dict[str, Any] | bytes | None]) -> None:
        self.handler = handler
        self.requests: list[dict[str, Any]] = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.host, self.port = self._sock.getsockname()
        self._sock.listen(16)
        self._sock.settimeout(0.1)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle, args=(conn,), daemon=True)
            t.start()

    def _handle(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(5.0)
            buf = bytearray()
            while True:
                try:
                    chunk = conn.recv(65536)
                except OSError:
                    return
                if not chunk:
                    return
                nl = chunk.find(b"\n")
                if nl != -1:
                    buf.extend(chunk[:nl])
                    break
                buf.extend(chunk)
            req = json.loads(buf.decode("utf-8"))
            self.requests.append(req)
            resp = self.handler(req)
            if resp is None:
                return  # simulate EOF / dropped connection
            if isinstance(resp, bytes):
                conn.sendall(resp)
            else:
                out = dict(resp)
                out.setdefault("id", req.get("id", ""))
                out.setdefault("stdout", "")
                out.setdefault("stderr", "")
                out.setdefault("elapsed_ms", 1.2)
                conn.sendall((json.dumps(out) + "\n").encode("utf-8"))

    def close(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)


@pytest.fixture
def mock_bridge_factory():
    servers: list[MockBridgeServer] = []

    def _start(handler: Callable[[dict[str, Any]], dict[str, Any] | bytes | None]) -> MockBridgeServer:
        srv = MockBridgeServer(handler)
        servers.append(srv)
        return srv

    yield _start
    for s in servers:
        s.close()


@pytest.fixture
def isolated_data_dir(tmp_path, monkeypatch):
    data_dir = tmp_path / "vw_mcp_data"
    data_dir.mkdir()
    monkeypatch.setenv("VW_MCP_DATA_DIR", str(data_dir))
    return data_dir


@pytest.fixture
def wired_mock_bridge(mock_bridge_factory, isolated_data_dir):
    """Start a default-echo mock bridge and point the global MCP client at it."""
    del isolated_data_dir
    state: dict[str, Any] = {"handler": None}

    def _dispatch(req: dict[str, Any]) -> dict[str, Any] | bytes | None:
        custom = state["handler"]
        if custom is not None:
            return custom(req)
        method = req.get("method")
        params = req.get("params") or {}
        if method == "ping":
            return {
                "ok": True,
                "result": {
                    "pong": True,
                    "protocol_version": "3.0.0",
                    "plugin_version": "3.0.0",
                    "port": 9878,
                    "pid": 12345,
                    "vw_runtime_dir": "/mock/vw_runtime",
                },
            }
        if method == "host_info":
            return {
                "ok": True,
                "result": {
                    "host_id": 1,
                    "version": 31,
                    "major_rev": 4,
                    "minor_rev": 0,
                    "product_name": "Vectorworks 2026",
                    "product_version": "31.4.0",
                    "doc_name": "TestPlan.vwx",
                    "doc_path": "/tmp/TestPlan.vwx",
                    "doc_saved": True,
                    "units": {"format": 1, "units_per_inch": 25.4, "unit_mark": "mm", "display_accuracy": 1},
                },
            }
        if method == "run_command":
            cmd = params.get("command")
            args = params.get("args") or {}
            if cmd == "draw_batch":
                items = args.get("items") or []
                return {
                    "ok": True,
                    "result": {
                        "made": len(items),
                        "requested": len(items),
                        "items": [{"k": it.get("k"), "uuid": f"uuid-{i+1}"} for i, it in enumerate(items)],
                    },
                }
            if cmd == "measure_symbols":
                names = args.get("names") or []
                return {
                    "ok": True,
                    "result": {
                        "symbols": {
                            n: {"w": 1600.0, "d": 800.0, "offset_x": 10.0, "offset_y": -5.0}
                            for n in names
                        }
                    },
                }
            return {"ok": True, "result": {"echo_command": cmd, "echo_args": args}}
        return {"ok": True, "result": {"echo_method": method, "echo_params": params}}

    srv = mock_bridge_factory(_dispatch)
    old_client = VWClient()
    set_client(VWClient(host=srv.host, port=srv.port, timeout_s=5.0, busy_retries=2, busy_backoff_s=0.01))
    yield srv, state
    set_client(old_client)
