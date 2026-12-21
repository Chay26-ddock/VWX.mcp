"""Resilient TCP NDJSON client for the Vectorworks 2026 native C++ MCP bridge.

Wire protocol (v3.0.0):
  Transport : TCP loopback 127.0.0.1:9878 (env VW_MCP_HOST, VW_MCP_PORT, VW_MCP_TIMEOUT)
  Framing   : Single-line UTF-8 JSON + '\\n' (up to 32 MB per frame)
  Request   : {"id": str, "method": str, "params": dict, "timeout_ms": int}
  Success   : {"id": str, "ok": true, "result": any, "stdout": str, "stderr": str, "elapsed_ms": float}
  Error     : {"id": str, "ok": false, "error": {"code": str, "message": str, "traceback": str},
               "stdout": str, "stderr": str, "elapsed_ms": float}
"""

from __future__ import annotations

import json
import os
import socket
import time
import uuid
from typing import Any

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9878
DEFAULT_TIMEOUT_S = 30.0
MAX_FRAME_BYTES = 128 * 1024 * 1024  # 128 MB
RECV_CHUNK_BYTES = 65536
SOCKET_GRACE_S = 5.0  # Extra client-side margin beyond server-side timeout_ms

DEFAULT_BUSY_RETRIES = 3
DEFAULT_BUSY_BACKOFF_S = 0.25


class VWBridgeError(Exception):
    """Base error for all Vectorworks MCP bridge failures."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "bridge_error",
        traceback: str = "",
        stdout: str = "",
        stderr: str = "",
        hint: str = "",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.traceback = traceback
        self.stdout = stdout
        self.stderr = stderr
        self.hint = hint

    def to_dict(self) -> dict[str, Any]:
        err: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
        }
        if self.traceback:
            err["traceback"] = self.traceback
        if self.hint:
            err["hint"] = self.hint
        out: dict[str, Any] = {"ok": False, "error": err}
        if self.stdout:
            out["stdout"] = self.stdout
        if self.stderr:
            out["stderr"] = self.stderr
        return out


class VWConnectionError(VWBridgeError):
    """Raised when the TCP bridge inside Vectorworks 2026 is unreachable."""


class VWTimeoutError(VWBridgeError):
    """Raised when Vectorworks does not reply within the timeout."""


class VWProtocolError(VWBridgeError):
    """Raised on malformed NDJSON frames or oversized messages."""


class VWRemoteError(VWBridgeError):
    """Raised when the Vectorworks plugin returns an error response (ok=False)."""


def _env_host() -> str:
    return os.environ.get("VW_MCP_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST


def _env_port() -> int:
    raw = os.environ.get("VW_MCP_PORT", str(DEFAULT_PORT)).strip()
    try:
        port = int(raw)
        if 1 <= port <= 65535:
            return port
    except ValueError:
        pass
    return DEFAULT_PORT


def _env_timeout_s() -> float:
    raw = os.environ.get("VW_MCP_TIMEOUT", str(DEFAULT_TIMEOUT_S)).strip()
    try:
        val = float(raw)
        if val > 0:
            return val
    except ValueError:
        pass
    return DEFAULT_TIMEOUT_S


def _clean_dict(d: dict[str, Any] | None) -> dict[str, Any]:
    if not d:
        return {}
    return {k: v for k, v in d.items() if v is not None}


class VWClient:
    """Thread-safe, connection-per-request NDJSON TCP client for Vectorworks 2026."""

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        timeout_s: float | None = None,
        *,
        busy_retries: int = DEFAULT_BUSY_RETRIES,
        busy_backoff_s: float = DEFAULT_BUSY_BACKOFF_S,
        max_frame_bytes: int = MAX_FRAME_BYTES,
    ) -> None:
        self._host = host
        self._port = port
        self._timeout_s = timeout_s
        self.busy_retries = max(0, int(busy_retries))
        self.busy_backoff_s = max(0.0, float(busy_backoff_s))
        self.max_frame_bytes = int(max_frame_bytes)

    @property
    def host(self) -> str:
        return self._host if self._host is not None else _env_host()

    @property
    def port(self) -> int:
        return self._port if self._port is not None else _env_port()

    @property
    def timeout_s(self) -> float:
        return self._timeout_s if self._timeout_s is not None else _env_timeout_s()

    def _connection_hint(self) -> str:
        return (
            f"Could not connect to Vectorworks 2026 MCP plugin at {self.host}:{self.port}. "
            "Checklist: (1) Launch Vectorworks 2026 and open a document; "
            "(2) Confirm VectorworksMCP.vwlibrary is installed in "
            "'~/Library/Application Support/Vectorworks/2026/Plug-ins/' "
            "(run scripts/install.sh if needed) and restart Vectorworks; "
            "(3) Check ~/Library/Logs/VectorworksMCP.log: if it does not exist, Vectorworks never loaded the plugin "
            "(run scripts/smoke_test.py for a diagnosis); "
            "(4) Verify VW_MCP_PORT matches the plugin port (default 9878)."
        )

    def _send_once(self, payload: bytes, sock_timeout: float) -> dict[str, Any]:
        if len(payload) > self.max_frame_bytes:
            raise VWProtocolError(
                f"Request payload ({len(payload)} bytes) exceeds max frame limit "
                f"({self.max_frame_bytes} bytes).",
                code="frame_too_large",
            )

        try:
            with socket.create_connection((self.host, self.port), timeout=min(sock_timeout, 5.0)) as sock:
                sock.settimeout(sock_timeout)
                sock.sendall(payload)

                buf = bytearray()
                while True:
                    chunk = sock.recv(RECV_CHUNK_BYTES)
                    if not chunk:
                        break
                    nl_idx = chunk.find(b"\n")
                    if nl_idx != -1:
                        buf.extend(chunk[:nl_idx])
                        if len(buf) > self.max_frame_bytes:
                            raise VWProtocolError(
                                f"Response frame exceeds max size ({self.max_frame_bytes} bytes).",
                                code="frame_too_large",
                            )
                        break
                    buf.extend(chunk)
                    if len(buf) > self.max_frame_bytes:
                        raise VWProtocolError(
                            f"Response frame exceeds max size ({self.max_frame_bytes} bytes).",
                            code="frame_too_large",
                        )
        except VWBridgeError:
            raise
        except ConnectionRefusedError as exc:
            raise VWConnectionError(
                f"Connection refused at {self.host}:{self.port}.",
                code="connection_refused",
                hint=self._connection_hint(),
            ) from exc
        except socket.timeout as exc:
            raise VWTimeoutError(
                f"Timed out after {sock_timeout:.1f}s waiting for Vectorworks at {self.host}:{self.port}.",
                code="timeout",
                hint=(
                    "Vectorworks may have a modal dialog open, be busy rendering, or running a long "
                    "operation. Dismiss any open dialog in Vectorworks and retry, or increase timeout_ms."
                ),
            ) from exc
        except OSError as exc:
            raise VWConnectionError(
                f"Network error talking to {self.host}:{self.port}: {exc}",
                code="connection_error",
                hint=self._connection_hint(),
            ) from exc

        if not buf:
            raise VWProtocolError(
                "Vectorworks bridge closed the connection before sending a response.",
                code="empty_response",
                hint="Check ~/Library/Logs/VectorworksMCP.log for plugin errors.",
            )

        try:
            text = buf.decode("utf-8")
            data = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            preview = bytes(buf[:200]).decode("utf-8", errors="replace")
            raise VWProtocolError(
                f"Malformed JSON response from Vectorworks bridge: {exc} (preview: {preview!r})",
                code="invalid_json",
            ) from exc

        if not isinstance(data, dict):
            raise VWProtocolError(
                f"Expected JSON object response from Vectorworks bridge, got {type(data).__name__}.",
                code="invalid_response",
            )
        return data

    def call_native_raw(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout_ms: int | None = None,
    ) -> dict[str, Any]:
        """Send a native bridge request and return the full wire envelope on success.

        Automatically retries up to `busy_retries` times with exponential/linear
        backoff (250ms * attempt) when Vectorworks replies with error.code == "busy".
        Raises VWBridgeError subclasses on failure.
        """
        eff_timeout_ms = (
            int(timeout_ms)
            if timeout_ms is not None
            else int(round(self.timeout_s * 1000.0))
        )
        eff_timeout_ms = max(500, min(eff_timeout_ms, 300_000))
        sock_timeout = (eff_timeout_ms / 1000.0) + SOCKET_GRACE_S

        cleaned_params = _clean_dict(params)
        attempt = 0

        while True:
            req_id = uuid.uuid4().hex[:12]
            req = {
                "id": req_id,
                "method": method,
                "params": cleaned_params,
                "timeout_ms": eff_timeout_ms,
            }
            payload = (json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8")
            resp = self._send_once(payload, sock_timeout=sock_timeout)

            if resp.get("ok") is True:
                return resp

            err = resp.get("error") or {}
            if not isinstance(err, dict):
                err = {"code": "internal", "message": str(err)}
            code = str(err.get("code") or "internal")
            message = str(err.get("message") or f"Vectorworks method '{method}' failed")
            tb = str(err.get("traceback") or "")
            stdout = str(resp.get("stdout") or "")
            stderr = str(resp.get("stderr") or "")

            if code == "busy" and attempt < self.busy_retries:
                attempt += 1
                time.sleep(self.busy_backoff_s * attempt)
                continue

            hint = ""
            if code == "busy":
                hint = (
                    "Vectorworks is currently busy (e.g. a modal dialog is open or an undo "
                    "transaction is active). Close any open dialog in Vectorworks and retry."
                )
            elif code == "no_document":
                hint = (
                    "Vectorworks has no drawing open (e.g. it is on the welcome screen). Ask the "
                    "user to open or create a drawing, then retry. Do not retry until they have."
                )
            elif code == "timeout":
                raise VWTimeoutError(
                    message,
                    code="timeout",
                    traceback=tb,
                    stdout=stdout,
                    stderr=stderr,
                    hint="The operation exceeded timeout_ms inside Vectorworks. Retry with a higher timeout.",
                )

            raise VWRemoteError(
                message,
                code=code,
                traceback=tb,
                stdout=stdout,
                stderr=stderr,
                hint=hint,
            )

    def call_native(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout_ms: int | None = None,
    ) -> dict[str, Any]:
        """Invoke a native C++ bridge method and return its `result` dict."""
        resp = self.call_native_raw(method, params=params, timeout_ms=timeout_ms)
        result = resp.get("result")
        if isinstance(result, dict):
            return result
        return {"value": result}

    def run_command(
        self,
        command: str,
        args: dict[str, Any] | None = None,
        *,
        undo_name: str | None = None,
        wrap_undo: bool = False,
        timeout_ms: int | None = None,
        runtime_dir: str | None = None,
    ) -> dict[str, Any]:
        """Dispatch a canonical `vw_runtime` command through the native `run_command` method."""
        params: dict[str, Any] = {
            "command": command,
            "args": _clean_dict(args),
            "wrap_undo": bool(wrap_undo),
        }
        if undo_name:
            params["undo_name"] = undo_name
        if runtime_dir:
            params["runtime_dir"] = runtime_dir
        resp = self.call_native_raw("run_command", params=params, timeout_ms=timeout_ms)
        result = resp.get("result")
        if isinstance(result, dict):
            return result
        return {"value": result}


# Shared default client instance used by MCP tools unless overridden in tests.
_default_client = VWClient()


def get_client() -> VWClient:
    return _default_client


def set_client(client: VWClient) -> None:
    global _default_client
    _default_client = client
