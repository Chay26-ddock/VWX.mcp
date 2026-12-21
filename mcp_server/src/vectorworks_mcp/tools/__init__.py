"""Shared helpers for Vectorworks MCP tool modules."""

from __future__ import annotations

from typing import Any

from mcp.types import ImageContent, TextContent

from ..client import VWBridgeError, get_client


def clean_params(d: dict[str, Any]) -> dict[str, Any]:
    """Drop None values so wire payloads stay compact and clean."""
    return {k: v for k, v in d.items() if v is not None}


def safe_native(
    method: str,
    params: dict[str, Any] | None = None,
    *,
    timeout_ms: int | None = None,
    include_envelope: bool = False,
) -> dict[str, Any]:
    """Call a native C++ bridge method, catching VWBridgeError into a structured dict."""
    try:
        client = get_client()
        if include_envelope:
            resp = client.call_native_raw(method, params=clean_params(params or {}), timeout_ms=timeout_ms)
            out: dict[str, Any] = {"ok": True}
            result = resp.get("result")
            if isinstance(result, dict):
                out.update(result)
            else:
                out["result"] = result
            if resp.get("stdout") and "stdout" not in out:
                out["stdout"] = resp["stdout"]
            if resp.get("stderr") and "stderr" not in out:
                out["stderr"] = resp["stderr"]
            if "elapsed_ms" in resp:
                out["elapsed_ms"] = resp["elapsed_ms"]
            return out
        result = client.call_native(method, params=clean_params(params or {}), timeout_ms=timeout_ms)
        return {"ok": True, **result}
    except VWBridgeError as exc:
        return exc.to_dict()


def safe_command(
    command: str,
    args: dict[str, Any] | None = None,
    *,
    undo_name: str | None = None,
    wrap_undo: bool = False,
    timeout_ms: int | None = None,
) -> dict[str, Any]:
    """Call a canonical `vw_runtime` command, catching VWBridgeError into a structured dict."""
    try:
        result = get_client().run_command(
            command,
            args=clean_params(args or {}),
            undo_name=undo_name,
            wrap_undo=wrap_undo,
            timeout_ms=timeout_ms,
        )
        return {"ok": True, **result}
    except VWBridgeError as exc:
        return exc.to_dict()


def make_image_content(data_b64: str, mime_type: str = "image/png") -> ImageContent:
    """Construct an MCP ImageContent compatible with both mcp 1.x and 2.x."""
    if "mime_type" in ImageContent.model_fields:
        return ImageContent(type="image", data=data_b64, mime_type=mime_type)
    return ImageContent(type="image", data=data_b64, mimeType=mime_type)  # type: ignore[call-arg]


def make_text_content(text: str) -> TextContent:
    return TextContent(type="text", text=text)
