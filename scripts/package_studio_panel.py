#!/usr/bin/env python3
"""Build & install the D/DOCK Studio Panel macOS application (.app / .dmg / .zip).

Modes:
  1. Release packaging (default):
       python3 scripts/package_studio_panel.py --clean-old
     Produces in dist/:
       - DDOCK-Studio-Panel-v<version>-macOS.dmg
           Downloadable drag-to-Applications disk image containing a SELF-CONTAINED
           D-DOCK Studio Panel.app (auto-installs VW 2026 plugin + vw_runtime +
           standalone server on first launch, then opens the live Studio Panel).
       - DDOCK-Studio-Panel-v<version>-macOS.zip
           1-click installer folder (1. Install Studio Panel.command + .app + payload).
       - VectorworksMCP-<version>-macOS-universal.zip
           Standalone universal (arm64 + x86_64) Vectorworks 2026 C++ plugin archive.

  2. Repo install mode (invoked automatically by scripts/install.sh):
       python3 scripts/package_studio_panel.py --install-app
     Builds D-DOCK Studio Panel.app and installs it into /Applications/
     (falling back to ~/Applications/ if /Applications is not writable).
"""

from __future__ import annotations

import argparse
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INIT_PY = REPO_ROOT / "mcp_server" / "src" / "vectorworks_mcp" / "__init__.py"
PLUGIN_BUNDLE = REPO_ROOT / "plugin" / "build" / "VectorworksMCP.vwlibrary"
VW_RUNTIME_SRC = REPO_ROOT / "vw_runtime"
MCP_SERVER_SRC = REPO_ROOT / "mcp_server"
DIST_DIR = REPO_ROOT / "dist"
APP_NAME = "D-DOCK Studio Panel.app"


def read_version() -> str:
    text = INIT_PY.read_text(encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not m:
        raise RuntimeError(f"Could not find __version__ in {INIT_PY}")
    return m.group(1)


def run(cmd: list[str], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, text=True, capture_output=True, check=check)


def verify_plugin_bundle(bundle: Path, expected_version: str) -> None:
    if not bundle.is_dir():
        raise RuntimeError(
            f"Built plugin not found at {bundle}. Build it first with:\n"
            f"  make -C plugin UNIVERSAL=1 verify"
        )
    binary = bundle / "Contents" / "MacOS" / "VectorworksMCP"
    info_plist = bundle / "Contents" / "Info.plist"
    if not binary.is_file() or not info_plist.is_file():
        raise RuntimeError(f"Incomplete plugin bundle at {bundle}")

    plist = plistlib.loads(info_plist.read_bytes())
    bundle_ver = str(plist.get("CFBundleShortVersionString", ""))
    if bundle_ver != expected_version:
        raise RuntimeError(
            f"Plugin version mismatch: Info.plist has {bundle_ver!r}, expected {expected_version!r}. "
            f"Rebuild with: make -C plugin clean && make -C plugin UNIVERSAL=1 verify"
        )

    file_out = run(["file", str(binary)]).stdout
    if "arm64" not in file_out or "x86_64" not in file_out:
        raise RuntimeError(f"Plugin binary is not universal (arm64 + x86_64):\n{file_out}")

    run(["codesign", "-vv", "--deep", "--strict", str(bundle)])


def _write_fallback_png(out_png: Path, size: int = 512) -> None:
    """Pure-stdlib monochrome D/ squircle fallback icon (used only if swift is unavailable)."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    pad = size * 0.10
    rad = size * 0.18
    cx = size * 0.5
    cy = size * 0.5
    half = size * 0.5 - pad - rad

    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            dx = max(abs(x - cx) - half, 0.0)
            dy = max(abs(y - cy) - half, 0.0)
            inside = (dx * dx + dy * dy) <= (rad * rad)
            if not inside:
                raw.extend((0, 0, 0, 0))
                continue
            # Minimal centered D/ mark in normalized coords [0..1]
            nx = (x - pad) / (size - 2 * pad)
            ny = (y - pad) / (size - 2 * pad)
            is_white = False
            # Vertical stem of D
            if 0.22 <= nx <= 0.30 and 0.30 <= ny <= 0.70:
                is_white = True
            # Curved bowl of D
            elif nx >= 0.28 and 0.30 <= ny <= 0.70:
                ddx = (nx - 0.30) / 0.22
                ddy = (ny - 0.50) / 0.20
                d2 = ddx * ddx + ddy * ddy
                if 0.42 <= d2 <= 1.0:
                    is_white = True
            # Diagonal slash /
            if 0.30 <= ny <= 0.70:
                sx = 0.74 - 0.22 * (ny - 0.30) / 0.40
                if abs(nx - sx) <= 0.042:
                    is_white = True
            if is_white:
                raw.extend((255, 255, 255, 255))
            else:
                g = int(30 - 14 * ny)
                raw.extend((g, g, g, 255))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + _chunk(b"IEND", b"")
    out_png.write_bytes(png)


def generate_app_icon_icns(dest_icns: Path) -> None:
    """Render a crisp 1024x1024 monochrome D/ squircle icon via CoreGraphics (swift) + iconutil."""
    with tempfile.TemporaryDirectory(prefix="ddock_icon_") as tmp:
        tmp_path = Path(tmp)
        master_png = tmp_path / "icon_1024.png"
        iconset_dir = tmp_path / "AppIcon.iconset"
        iconset_dir.mkdir()

        rendered_via_swift = False
        if shutil.which("swift"):
            swift_code = f'''
import AppKit
import CoreGraphics
import Foundation

let size: CGFloat = 1024.0
let outPath = "{master_png.as_posix()}"

guard let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: Int(size),
    pixelsHigh: Int(size),
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .deviceRGB,
    bytesPerRow: 0,
    bitsPerPixel: 0
) else {{
    fputs("Failed to create bitmap\\n", stderr)
    exit(1)
}}

NSGraphicsContext.saveGraphicsState()
let ctx = NSGraphicsContext(bitmapImageRep: rep)!
NSGraphicsContext.current = ctx
let cg = ctx.cgContext

cg.setAllowsAntialiasing(true)
cg.setShouldAntialias(true)
cg.clear(CGRect(x: 0, y: 0, width: size, height: size))

let pad: CGFloat = 100.0
let rect = CGRect(x: pad, y: pad, width: size - pad * 2, height: size - pad * 2)
let radius: CGFloat = 185.0
let bgPath = CGPath(roundedRect: rect, cornerWidth: radius, cornerHeight: radius, transform: nil)

cg.saveGState()
cg.setShadow(offset: CGSize(width: 0, height: -18), blur: 34, color: CGColor(gray: 0.0, alpha: 0.35))
cg.addPath(bgPath)
cg.setFillColor(CGColor(red: 0.067, green: 0.067, blue: 0.067, alpha: 1.0))
cg.fillPath()
cg.restoreGState()

cg.saveGState()
cg.addPath(bgPath)
cg.clip()
let cs = CGColorSpaceCreateDeviceRGB()
let colors = [
    CGColor(red: 0.125, green: 0.125, blue: 0.125, alpha: 1.0),
    CGColor(red: 0.047, green: 0.047, blue: 0.047, alpha: 1.0)
] as CFArray
if let grad = CGGradient(colorsSpace: cs, colors: colors, locations: [0.0, 1.0]) {{
    cg.drawLinearGradient(
        grad,
        start: CGPoint(x: size / 2, y: rect.maxY),
        end: CGPoint(x: size / 2, y: rect.minY),
        options: []
    )
}}
cg.restoreGState()

let strokeRect = rect.insetBy(dx: 3.0, dy: 3.0)
let strokePath = CGPath(roundedRect: strokeRect, cornerWidth: radius - 3.0, cornerHeight: radius - 3.0, transform: nil)
cg.addPath(strokePath)
cg.setStrokeColor(CGColor(red: 0.24, green: 0.24, blue: 0.24, alpha: 1.0))
cg.setLineWidth(6.0)
cg.strokePath()

let markW: CGFloat = 530.0
let scale: CGFloat = markW / 220.0
let markH: CGFloat = 136.0 * scale
let ox: CGFloat = (size - markW) / 2.0
let oy: CGFloat = (size + markH) / 2.0 + 4.0

cg.saveGState()
cg.translateBy(x: ox, y: oy)
cg.scaleBy(x: scale, y: -scale)

let dPath = CGMutablePath()
dPath.move(to: CGPoint(x: 3, y: 4))
dPath.addLine(to: CGPoint(x: 44.5, y: 4))
dPath.addArc(center: CGPoint(x: 44.5, y: 68.5), radius: 64.5, startAngle: -.pi / 2, endAngle: .pi / 2, clockwise: false)
dPath.addLine(to: CGPoint(x: 3, y: 133))
dPath.closeSubpath()

let innerPath = CGMutablePath()
innerPath.move(to: CGPoint(x: 28, y: 30))
innerPath.addLine(to: CGPoint(x: 45, y: 30))
let t = CGAffineTransform(translationX: 45, y: 68.5).scaledBy(x: 39.0, y: 38.5)
innerPath.addArc(center: .zero, radius: 1.0, startAngle: -.pi / 2, endAngle: .pi / 2, clockwise: false, transform: t)
innerPath.addLine(to: CGPoint(x: 28, y: 107))
innerPath.closeSubpath()

dPath.addPath(innerPath)
cg.addPath(dPath)
cg.setFillColor(CGColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 1.0))
cg.fillPath(using: .evenOdd)

let slash = CGMutablePath()
slash.move(to: CGPoint(x: 187, y: 4))
slash.addLine(to: CGPoint(x: 216, y: 4))
slash.addLine(to: CGPoint(x: 140, y: 133))
slash.addLine(to: CGPoint(x: 111, y: 133))
slash.closeSubpath()

cg.addPath(slash)
cg.setFillColor(CGColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 1.0))
cg.fillPath()
cg.restoreGState()

NSGraphicsContext.restoreGraphicsState()

guard let pngData = rep.representation(using: .png, properties: [:]) else {{
    fputs("Failed to encode PNG\\n", stderr)
    exit(1)
}}
try pngData.write(to: URL(fileURLWithPath: outPath))
'''
            swift_file = tmp_path / "render_icon.swift"
            swift_file.write_text(swift_code, encoding="utf-8")
            res = run(["swift", str(swift_file)], check=False)
            if res.returncode == 0 and master_png.is_file():
                rendered_via_swift = True

        if not rendered_via_swift:
            _write_fallback_png(master_png, size=1024)

        sizes = [
            ("icon_16x16.png", 16),
            ("icon_16x16@2x.png", 32),
            ("icon_32x32.png", 32),
            ("icon_32x32@2x.png", 64),
            ("icon_128x128.png", 128),
            ("icon_128x128@2x.png", 256),
            ("icon_256x256.png", 256),
            ("icon_256x256@2x.png", 512),
            ("icon_512x512.png", 512),
            ("icon_512x512@2x.png", 1024),
        ]
        for filename, px in sizes:
            out_png = iconset_dir / filename
            if px == 1024:
                shutil.copy2(master_png, out_png)
            else:
                run(["sips", "-z", str(px), str(px), str(master_png), "--out", str(out_png)])

        dest_icns.parent.mkdir(parents=True, exist_ok=True)
        run(["iconutil", "-c", "icns", str(iconset_dir), "-o", str(dest_icns)])


def copy_clean_tree(src: Path, dst: Path) -> None:
    def _ignore(_dir: str, names: list[str]) -> set[str]:
        skip = {"__pycache__", ".DS_Store", ".venv", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
        return {n for n in names if n in skip or n.endswith((".pyc", ".pyo", ".egg-info"))}

    shutil.copytree(src, dst, ignore=_ignore)


def populate_payload(payload_dir: Path) -> None:
    payload_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(PLUGIN_BUNDLE, payload_dir / "VectorworksMCP.vwlibrary", symlinks=True)
    copy_clean_tree(VW_RUNTIME_SRC, payload_dir / "vw_runtime")

    mcp_dst = payload_dir / "mcp_server"
    mcp_dst.mkdir()
    shutil.copy2(MCP_SERVER_SRC / "pyproject.toml", mcp_dst / "pyproject.toml")
    if (MCP_SERVER_SRC / "uv.lock").is_file():
        shutil.copy2(MCP_SERVER_SRC / "uv.lock", mcp_dst / "uv.lock")
    copy_clean_tree(MCP_SERVER_SRC / "src", mcp_dst / "src")
    # Strip OneDrive / Finder extended attributes before codesign
    run(["xattr", "-cr", str(payload_dir)], check=False)


def compile_native_macos_binary(dest_bin: Path) -> None:
    """Compile the native Swift/AppKit WKWebView desktop app binary (universal arm64 + x86_64)."""
    swift_src = REPO_ROOT / "scripts" / "macos_app" / "DDOCKStudioPanel.swift"
    if not swift_src.is_file():
        raise RuntimeError(f"Missing native Swift app source: {swift_src}")
    if not shutil.which("swiftc"):
        raise RuntimeError("swiftc is required to compile the native macOS desktop app (install Xcode Command Line Tools).")

    dest_bin.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ddock_swift_") as tmp:
        tmp_path = Path(tmp)
        arm_bin = tmp_path / "DDOCKStudioPanel_arm64"
        x86_bin = tmp_path / "DDOCKStudioPanel_x86_64"
        common_flags = [
            str(swift_src),
            "-O",
            "-framework", "AppKit",
            "-framework", "WebKit",
            "-framework", "Foundation",
        ]
        res_arm = run(["swiftc", *common_flags, "-target", "arm64-apple-macos14.0", "-o", str(arm_bin)], check=False)
        if res_arm.returncode != 0:
            raise RuntimeError(f"swiftc arm64 compile failed:\n{res_arm.stderr}\n{res_arm.stdout}")

        res_x86 = run(["swiftc", *common_flags, "-target", "x86_64-apple-macos14.0", "-o", str(x86_bin)], check=False)
        if res_x86.returncode == 0 and shutil.which("lipo"):
            run(["lipo", "-create", "-output", str(dest_bin), str(arm_bin), str(x86_bin)])
        else:
            shutil.copy2(arm_bin, dest_bin)

    dest_bin.chmod(0o755)


def build_desktop_app(app_dir: Path, version: str, *, embed_payload: bool = False) -> None:
    """Create the native macOS 'D-DOCK Studio Panel.app' desktop window bundle.

    Uses a compiled universal AppKit + WKWebView binary so it opens as a standalone
    macOS window (never launching Safari/Chrome). When `embed_payload=True`, the app
    also auto-installs VectorworksMCP.vwlibrary, vw_runtime, and the server on first launch.
    """
    contents = app_dir / "Contents"
    macos_dir = contents / "MacOS"
    res_dir = contents / "Resources"
    macos_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    info_plist = {
        "CFBundleDevelopmentRegion": "English",
        "CFBundleDisplayName": "D-DOCK Studio Panel",
        "CFBundleExecutable": "DDOCKStudioPanel",
        "CFBundleIconFile": "AppIcon",
        "CFBundleIdentifier": "com.ddock.vectorworks.studio-panel",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": "D-DOCK Studio Panel",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "LSMinimumSystemVersion": "14.0",
        "LSUIElement": False,
        "NSHighResolutionCapable": True,
        "NSAppTransportSecurity": {
            "NSAllowsLocalNetworking": True,
        },
    }
    (contents / "Info.plist").write_bytes(plistlib.dumps(info_plist))

    generate_app_icon_icns(res_dir / "AppIcon.icns")

    if embed_payload:
        populate_payload(res_dir / "payload")

    compile_native_macos_binary(macos_dir / "DDOCKStudioPanel")
    run(["codesign", "--force", "--deep", "--sign", "-", str(app_dir)])


def install_app_locally(version: str, *, desktop_link: bool = False) -> Path:
    """Build lightweight D-DOCK Studio Panel.app and install it in /Applications (or ~/Applications)."""
    target_parent = Path("/Applications")
    if not os.access(target_parent, os.W_OK):
        target_parent = Path.home() / "Applications"
        target_parent.mkdir(parents=True, exist_ok=True)
    dest_app = target_parent / APP_NAME

    with tempfile.TemporaryDirectory(prefix="ddock_app_") as tmp:
        staged = Path(tmp) / APP_NAME
        build_desktop_app(staged, version, embed_payload=False)
        if dest_app.exists():
            shutil.rmtree(dest_app)
        run(["ditto", str(staged), str(dest_app)])

    run(["touch", str(dest_app)], check=False)
    # Record installed version so future DMG updates can detect upgrades accurately
    state_dir = Path.home() / ".vectorworks-mcp"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "installed-version.txt").write_text(version + "\n", encoding="utf-8")

    if desktop_link:
        desk_link = Path.home() / "Desktop" / APP_NAME
        try:
            if desk_link.is_symlink() or desk_link.exists():
                if desk_link.is_symlink() or desk_link.is_file():
                    desk_link.unlink()
                else:
                    shutil.rmtree(desk_link)
            desk_link.symlink_to(dest_app)
        except OSError:
            pass

    return dest_app


def write_install_command(path: Path, version: str) -> None:
    script = f"""#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin:$PATH"

PKG_DIR="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
PAYLOAD_DIR="$PKG_DIR/payload"
APP_SRC="$PKG_DIR/{APP_NAME}"
DEST_PARENT="/Applications"
if [[ ! -w "$DEST_PARENT" ]]; then
  DEST_PARENT="$HOME/Applications"
  mkdir -p "$DEST_PARENT"
fi
DEST_APP="$DEST_PARENT/{APP_NAME}"
DESKTOP_APP="$HOME/Desktop/{APP_NAME}"

STATE_DIR="$HOME/.vectorworks-mcp"
RUNTIME_SERVER_DIR="$STATE_DIR/server"
RUNTIME_VW_DIR="$STATE_DIR/vw_runtime"
PID_FILE="$STATE_DIR/studio-panel.pid"
BUNDLE_NAME="VectorworksMCP.vwlibrary"
PORT="${{VW_MCP_UI_PORT:-8766}}"

clear || true
echo "============================================================"
echo "  D/DOCK Studio Panel Installer — v{version} (Vectorworks 2026)"
echo "============================================================"
echo ""

echo "==> [1/6] Clearing macOS Gatekeeper quarantine attributes..."
xattr -dr com.apple.quarantine "$PKG_DIR" 2>/dev/null || true

vw_user_folder() {{
  local raw
  raw="$(defaults read net.nemetschek.vectorworks.2026 "NNA User Folder" 2>/dev/null || true)"
  if [[ "$raw" == file://* ]]; then
    raw="${{raw#file://}}"
    raw="${{raw#localhost}}"
    raw="$(printf '%b' "${{raw//%/\\\\x}}")"
  fi
  raw="${{raw%/}}"
  printf '%s' "${{raw:-$HOME/Library/Application Support/Vectorworks/2026}}"
}}

VW_USER_DIR="$(vw_user_folder)"
VW_PLUGINS_DIR="$VW_USER_DIR/Plug-ins"
VW_APP_PLIST="/Applications/Vectorworks 2026/Vectorworks 2026.app/Contents/Info.plist"
VW_VERSION="$(defaults read "$VW_APP_PLIST" CFBundleShortVersionString 2>/dev/null || true)"

echo "    Vectorworks 2026 : ${{VW_VERSION:-Not detected in /Applications}}"
echo "    Plug-ins folder  : $VW_PLUGINS_DIR"
echo "    Application      : $DEST_APP"
echo ""

if [[ -f "$PID_FILE" ]]; then
  OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "    Stopping existing Studio Panel (PID $OLD_PID)..."
    kill "$OLD_PID" 2>/dev/null || true
    sleep 0.5
  fi
  rm -f "$PID_FILE"
fi

echo "==> [2/6] Checking Python runtime tool (uv)..."
if ! command -v uv >/dev/null 2>&1; then
  echo "    'uv' not found — installing automatically from astral.sh..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "Error: Could not find 'uv' after installation." >&2
  read -r -p "Press Enter to close..."
  exit 1
fi
echo "    Found uv: $(command -v uv) ($(uv --version))"

echo "==> [3/6] Installing $BUNDLE_NAME into Vectorworks 2026 Plug-ins..."
mkdir -p "$VW_PLUGINS_DIR"
rm -rf "$VW_PLUGINS_DIR/$BUNDLE_NAME"
ditto "$PAYLOAD_DIR/$BUNDLE_NAME" "$VW_PLUGINS_DIR/$BUNDLE_NAME"
xattr -dr com.apple.quarantine "$VW_PLUGINS_DIR/$BUNDLE_NAME" 2>/dev/null || true
codesign -vv --deep --strict "$VW_PLUGINS_DIR/$BUNDLE_NAME"
echo "    Installed: $VW_PLUGINS_DIR/$BUNDLE_NAME"

echo "==> [4/6] Deploying Vectorworks Python runtime into $RUNTIME_VW_DIR..."
mkdir -p "$STATE_DIR"
rm -rf "$RUNTIME_VW_DIR"
ditto "$PAYLOAD_DIR/vw_runtime" "$RUNTIME_VW_DIR"
find "$RUNTIME_VW_DIR" -name '__pycache__' -type d -exec rm -rf {{}} + 2>/dev/null || true
find "$RUNTIME_VW_DIR" -name '*.py[cod]' -type f -delete 2>/dev/null || true
echo "    Deployed: $RUNTIME_VW_DIR"

echo "==> [5/6] Installing standalone Studio Panel server into $RUNTIME_SERVER_DIR..."
mkdir -p "$RUNTIME_SERVER_DIR"
rm -rf "$RUNTIME_SERVER_DIR/src" "$RUNTIME_SERVER_DIR/pyproject.toml" "$RUNTIME_SERVER_DIR/uv.lock"
cp "$PAYLOAD_DIR/mcp_server/pyproject.toml" "$RUNTIME_SERVER_DIR/pyproject.toml"
if [[ -f "$PAYLOAD_DIR/mcp_server/uv.lock" ]]; then
  cp "$PAYLOAD_DIR/mcp_server/uv.lock" "$RUNTIME_SERVER_DIR/uv.lock"
fi
ditto "$PAYLOAD_DIR/mcp_server/src" "$RUNTIME_SERVER_DIR/src"
find "$RUNTIME_SERVER_DIR/src" -name '__pycache__' -type d -exec rm -rf {{}} + 2>/dev/null || true
(cd "$RUNTIME_SERVER_DIR" && uv sync --no-dev --extra excel --no-editable --reinstall-package vectorworks-mcp)
printf '%s\\n' "{version}" > "$STATE_DIR/installed-version.txt"
echo "    Installed: $RUNTIME_SERVER_DIR/.venv/bin/vectorworks-mcp"

echo "==> [6/6] Installing '{APP_NAME}' into $DEST_PARENT (and linking Desktop)..."
rm -rf "$DEST_APP"
ditto "$APP_SRC" "$DEST_APP"
xattr -dr com.apple.quarantine "$DEST_APP" 2>/dev/null || true
touch "$DEST_APP"
if [[ -d "$HOME/Desktop" ]]; then
  rm -rf "$DESKTOP_APP" 2>/dev/null || true
  ln -s "$DEST_APP" "$DESKTOP_APP" 2>/dev/null || true
fi
echo "    Installed: $DEST_APP"

echo ""
echo "============================================================"
echo "  Installation Complete! (D/DOCK Studio Panel v{version})"
echo "============================================================"
echo ""
echo "  NEXT STEPS:"
echo "    1. Fully QUIT Vectorworks 2026 (Cmd+Q) and reopen it."
echo "    2. Open any Vectorworks drawing."
echo "    3. Open 'D-DOCK Studio Panel' from Applications, Spotlight, or Desktop."
echo ""
read -r -p "Press Enter to close this window..."
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def write_uninstall_command(path: Path, version: str) -> None:
    script = f"""#!/usr/bin/env bash
set -euo pipefail

STATE_DIR="$HOME/.vectorworks-mcp"
PID_FILE="$STATE_DIR/studio-panel.pid"
DESKTOP_APP="$HOME/Desktop/{APP_NAME}"
SYS_APP="/Applications/{APP_NAME}"
USER_APP="$HOME/Applications/{APP_NAME}"
BUNDLE_NAME="VectorworksMCP.vwlibrary"

vw_user_folder() {{
  local raw
  raw="$(defaults read net.nemetschek.vectorworks.2026 "NNA User Folder" 2>/dev/null || true)"
  if [[ "$raw" == file://* ]]; then
    raw="${{raw#file://}}"
    raw="${{raw#localhost}}"
    raw="$(printf '%b' "${{raw//%/\\\\x}}")"
  fi
  raw="${{raw%/}}"
  printf '%s' "${{raw:-$HOME/Library/Application Support/Vectorworks/2026}}"
}}

VW_PLUGINS_DIR="$(vw_user_folder)/Plug-ins"

clear || true
echo "============================================================"
echo "  D/DOCK Studio Panel Uninstaller (v{version})"
echo "============================================================"
echo ""
echo "This will remove:"
echo "  - $SYS_APP / $USER_APP / $DESKTOP_APP"
echo "  - $VW_PLUGINS_DIR/$BUNDLE_NAME"
echo "  - $STATE_DIR/server"
echo "  - $STATE_DIR/vw_runtime"
echo ""
echo "(Saved schedule drafts & studio presets in $STATE_DIR will be kept.)"
echo ""
read -r -p "Continue? [y/N]: " ans
if [[ ! "$ans" =~ ^[Yy]$ ]]; then
  echo "Cancelled."
  read -r -p "Press Enter to close..."
  exit 0
fi

if [[ -f "$PID_FILE" ]]; then
  OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
    kill "$OLD_PID" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
fi

rm -rf "$SYS_APP" "$USER_APP" "$DESKTOP_APP"
rm -rf "$VW_PLUGINS_DIR/$BUNDLE_NAME"
rm -rf "$STATE_DIR/server" "$STATE_DIR/vw_runtime" "$STATE_DIR/installed-version.txt"

echo ""
echo "Uninstalled. Restart Vectorworks 2026 (Cmd+Q) to unload the plugin."
echo ""
read -r -p "Press Enter to close..."
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def write_readme(path: Path, version: str, *, dmg_mode: bool = False) -> None:
    if dmg_mode:
        text = f"""D/DOCK STUDIO PANEL — v{version} (Vectorworks 2026 · macOS)
============================================================

How to Install
--------------
1. Drag 'D-DOCK Studio Panel' onto the 'Applications' folder shortcut.
2. Open Applications and RIGHT-CLICK -> Open -> Open on 'D-DOCK Studio Panel'
   (first time only, because the app is ad-hoc signed rather than notarized).
3. Click 'Install' when prompted — the app automatically installs the
   Vectorworks 2026 plug-in, runtime, and local Studio Panel server.
4. Fully QUIT Vectorworks 2026 (Cmd+Q) and reopen it.
5. Open 'D-DOCK Studio Panel' anytime from Applications, Spotlight, or Dock.
   Opens directly in its own native macOS window connected live to Vectorworks.

Requirements
------------
- macOS 14 or newer (Apple Silicon or Intel)
- Vectorworks 2026 for macOS
- Internet access once during first-time setup (to fetch Python deps via uv)

Logs: ~/.vectorworks-mcp/logs/studio-panel.log
"""
    else:
        text = f"""D/DOCK STUDIO PANEL — v{version} (Vectorworks 2026 · macOS)
============================================================

How to Install (1 minute)
-------------------------
1. Double-click:  1. Install Studio Panel.command
   (If macOS says "unidentified developer", RIGHT-CLICK -> Open -> Open.)
2. Wait for the installer to finish (installs Vectorworks 2026 plug-in,
   local Studio Panel server, and 'D-DOCK Studio Panel' in Applications + Desktop).
3. Fully QUIT Vectorworks 2026 (Cmd+Q) and reopen it.
4. Open 'D-DOCK Studio Panel' from Applications, Spotlight, or Desktop.

Logs: ~/.vectorworks-mcp/logs/studio-panel.log
Uninstall: Double-click '2. Uninstall Studio Panel.command'
"""
    path.write_text(text, encoding="utf-8")


def create_clean_zip(source_dir: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    run(
        ["zip", "-r", "-y", "-q", str(zip_path), source_dir.name, "-x", "*.DS_Store", "*__pycache__*"],
        cwd=source_dir.parent,
    )


def create_dmg(dmg_stage: Path, dmg_path: Path, version: str) -> None:
    if dmg_path.exists():
        dmg_path.unlink()
    dmg_path.parent.mkdir(parents=True, exist_ok=True)
    run([
        "hdiutil", "create",
        "-volname", f"D-DOCK Studio Panel v{version}",
        "-srcfolder", str(dmg_stage),
        "-ov",
        "-format", "UDZO",
        str(dmg_path),
    ])


def verify_zip_hygiene(zip_path: Path) -> list[str]:
    out = run(["unzip", "-Z1", str(zip_path)]).stdout.splitlines()
    forbidden = ("CredentialsVectorworksMCP", ".venv/", "__pycache__/", "__MACOSX/", ".DS_Store", "/Users/")
    bad = [entry for entry in out if any(tok in entry for tok in forbidden)]
    if bad:
        raise RuntimeError(f"Zip {zip_path} contains forbidden entries:\n" + "\n".join(bad[:15]))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Build & install D/DOCK Studio Panel macOS app/DMG/ZIP.")
    parser.add_argument(
        "--install-app",
        action="store_true",
        help="Build and install D-DOCK Studio Panel.app directly into /Applications (or ~/Applications).",
    )
    parser.add_argument(
        "--desktop-link",
        action="store_true",
        help="With --install-app, also create a symlink on ~/Desktop.",
    )
    parser.add_argument(
        "--clean-old",
        action="store_true",
        help="Remove older dist/*.zip and dist/*.dmg archives for previous versions.",
    )
    args = parser.parse_args()

    version = read_version()

    if args.install_app:
        dest = install_app_locally(version, desktop_link=args.desktop_link)
        print(f"    Installed macOS app: {dest}")
        return 0

    print(f"Packaging D/DOCK Studio Panel v{version} (macOS universal)...")
    verify_plugin_bundle(PLUGIN_BUNDLE, version)
    print(f"  [OK] Verified universal plugin: {PLUGIN_BUNDLE}")

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    if args.clean_old:
        for pattern in ("*.zip", "*.dmg"):
            for old_file in DIST_DIR.glob(pattern):
                old_file.unlink()
                print(f"  [RM] Removed old archive: {old_file.name}")

    dmg_path = DIST_DIR / f"DDOCK-Studio-Panel-v{version}-macOS.dmg"
    panel_zip = DIST_DIR / f"DDOCK-Studio-Panel-v{version}-macOS.zip"
    plugin_zip = DIST_DIR / f"VectorworksMCP-{version}-macOS-universal.zip"

    with tempfile.TemporaryDirectory(prefix="ddock_pkg_") as tmp:
        tmp_path = Path(tmp)

        # 1. Downloadable drag-to-Applications DMG with self-contained .app
        dmg_stage = tmp_path / "dmg_stage"
        dmg_stage.mkdir()
        self_contained_app = dmg_stage / APP_NAME
        build_desktop_app(self_contained_app, version, embed_payload=True)
        (dmg_stage / "Applications").symlink_to("/Applications")
        write_readme(dmg_stage / "README.txt", version, dmg_mode=True)
        create_dmg(dmg_stage, dmg_path, version)
        dmg_mb = dmg_path.stat().st_size / (1024 * 1024)
        print(f"  [OK] Created {dmg_path.relative_to(REPO_ROOT)} ({dmg_mb:.2f} MB — self-contained drag-to-Applications DMG)")

        # 2. 1-click installer ZIP (.command + lightweight .app + payload)
        stage_root = tmp_path / f"DDOCK-Studio-Panel-v{version}"
        stage_root.mkdir()
        populate_payload(stage_root / "payload")
        build_desktop_app(stage_root / APP_NAME, version, embed_payload=False)
        write_install_command(stage_root / "1. Install Studio Panel.command", version)
        write_uninstall_command(stage_root / "2. Uninstall Studio Panel.command", version)
        write_readme(stage_root / "README.txt", version, dmg_mode=False)

        create_clean_zip(stage_root, panel_zip)
        entries = verify_zip_hygiene(panel_zip)
        size_mb = panel_zip.stat().st_size / (1024 * 1024)
        print(f"  [OK] Created {panel_zip.relative_to(REPO_ROOT)} ({size_mb:.2f} MB, {len(entries)} entries)")

        # 3. Standalone universal plugin ZIP
        plugin_stage = tmp_path / "VectorworksMCP.vwlibrary"
        shutil.copytree(PLUGIN_BUNDLE, plugin_stage, symlinks=True)
        create_clean_zip(plugin_stage, plugin_zip)
        p_entries = verify_zip_hygiene(plugin_zip)
        p_mb = plugin_zip.stat().st_size / (1024 * 1024)
        print(f"  [OK] Created {plugin_zip.relative_to(REPO_ROOT)} ({p_mb:.2f} MB, {len(p_entries)} entries)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
