"""Zero-CDN Vectorworks Studio Control Panel HTML assembler.

Assembles modular local assets from `ui_parts/` (`styles.css`, `body.html`,
`app_core.js`, `app_upgrades.js`) into a single self-contained HTML document
with zero external network/CDN dependencies.
"""

from __future__ import annotations

from pathlib import Path

_UI_PARTS_DIR = Path(__file__).resolve().parent / "ui_parts"


def _read_part(filename: str) -> str:
    return (_UI_PARTS_DIR / filename).read_text(encoding="utf-8")


def build_control_panel_html(version: str) -> str:
    """Return the complete Control Panel HTML with version string injected."""
    styles = _read_part("styles.css")
    body = _read_part("body.html").replace("__VERSION__", version)
    js_core = _read_part("app_core.js").replace("__VERSION__", version)
    js_upgrades = _read_part("app_upgrades.js").replace("__VERSION__", version)
    js_tutorials = _read_part("app_tutorials.js").replace("__VERSION__", version)
    js_auth = _read_part("app_auth_landing.js").replace("__VERSION__", version)

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<meta name="vw-panel-token" content="__PANEL_TOKEN__">\n'
        "<title>Vectorworks Studio Control Panel</title>\n"
        "<style>\n"
        f"{styles}"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        f"{body}\n"
        "<script>\n"
        "(function() {\n"
        f"{js_core}\n"
        f"{js_upgrades}\n"
        f"{js_tutorials}\n"
        f"{js_auth}\n"
        "})();\n"
        "</script>\n"
        "</body>\n"
        "</html>\n"
    )
