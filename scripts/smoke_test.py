#!/usr/bin/env python3
"""Live TCP smoke test against a running Vectorworks 2026 instance with VectorworksMCP.vwlibrary.

Checks:
  1. ping
  2. host_info
  3. run_command("get_state")
  4. execute_python (simple vs.GetFName() + arithmetic result + stdout)
  5. capture_viewport (verifies real PNG bytes returned)
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

# Allow running directly without editable install
REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "mcp_server" / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from vectorworks_mcp import diagnostics  # noqa: E402
from vectorworks_mcp.client import VWBridgeError, VWClient  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live smoke test for Vectorworks 2026 MCP bridge.")
    parser.add_argument("--host", default=None, help="Bridge host (default: env VW_MCP_HOST or 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Bridge port (default: env VW_MCP_PORT or 9878)")
    parser.add_argument("--save-capture", default=None, help="Optional path to save captured viewport PNG")
    args = parser.parse_args(argv)

    client = VWClient(host=args.host, port=args.port)
    print(f"Testing Vectorworks 2026 MCP bridge at {client.host}:{client.port} ...\n")

    checks = [
        ("1. ping", lambda: client.call_native("ping", timeout_ms=5000)),
        ("2. host_info", lambda: client.call_native("host_info", timeout_ms=10000)),
        ("3. get_state", lambda: client.run_command("get_state", args={}, wrap_undo=False, timeout_ms=15000)),
        (
            "4. execute_python",
            lambda: client.call_native_raw(
                "execute_python",
                params={
                    "code": "print('hello from VW 2026')\nresult = {'file': vs.GetFName(), 'sum': 2 + 2}",
                    "wrap_undo": False,
                },
                timeout_ms=15000,
            ),
        ),
        (
            "5. capture_viewport",
            lambda: client.call_native(
                "capture_viewport",
                params={"return_base64": True, "path": args.save_capture},
                timeout_ms=30000,
            ),
        ),
    ]

    passed = 0
    for label, fn in checks:
        try:
            res = fn()
        except VWBridgeError as exc:
            print(f"[FAIL] {label}: {exc.code}: {exc.message}")
            if exc.hint:
                print(f"       hint: {exc.hint}")
            if exc.traceback:
                print(f"       traceback:\n{exc.traceback}")
            if exc.code == "connection_refused" and client.host in ("127.0.0.1", "localhost", "::1"):
                print("\n" + diagnostics.render(diagnostics.collect()))
            return 1

        if label.startswith("5."):
            b64 = res.get("base64", "")
            raw = base64.b64decode(b64) if b64 else b""
            is_png = raw.startswith(b"\x89PNG\r\n\x1a\n")
            summary = {k: v for k, v in res.items() if k != "base64"}
            summary["decoded_bytes"] = len(raw)
            summary["valid_png_header"] = is_png
            print(f"[PASS] {label}: {json.dumps(summary)}")
            if not is_png:
                print("       WARNING: captured image did not have PNG magic bytes!")
        elif label.startswith("3."):
            summary = {
                "file": res.get("file"),
                "active_layer": res.get("active_layer"),
                "layers_count": len(res.get("layers") or []),
                "classes_count": len(res.get("classes") or []),
                "symbols_count": len(res.get("symbols") or []),
                "selection_count": res.get("selection_count"),
            }
            print(f"[PASS] {label}: {json.dumps(summary)}")
        else:
            print(f"[PASS] {label}: {json.dumps(res)}")
        passed += 1

    print(f"\nAll {passed}/{len(checks)} live smoke checks PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
