#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN_DIR="$REPO_ROOT/plugin"
VW_RUNTIME_SRC="$REPO_ROOT/vw_runtime"
MCP_DIR="$REPO_ROOT/mcp_server"
RUNTIME_SERVER_DIR="$HOME/.vectorworks-mcp/server"
RUNTIME_VW_DIR="$HOME/.vectorworks-mcp/vw_runtime"
# Vectorworks can be set to another user folder; install where it really looks for plug-ins
vw_user_folder() {
  local raw
  raw="$(defaults read net.nemetschek.vectorworks.2026 "NNA User Folder" 2>/dev/null || true)"
  if [[ "$raw" == file://* ]]; then
    raw="${raw#file://}"
    raw="${raw#localhost}"
    raw="$(printf '%b' "${raw//%/\\x}")"
  fi
  raw="${raw%/}"
  printf '%s' "${raw:-$HOME/Library/Application Support/Vectorworks/2026}"
}
VW_USER_DIR="$(vw_user_folder)"
VW_PLUGINS_DIR="$VW_USER_DIR/Plug-ins"
VW_TESTED_BUILD="858309"
VW_APP_PLIST="/Applications/Vectorworks 2026/Vectorworks 2026.app/Contents/Info.plist"
BUNDLE_NAME="VectorworksMCP.vwlibrary"

UNIVERSAL="${UNIVERSAL:-1}"
SKIP_PLUGIN_BUILD="${SKIP_PLUGIN_BUILD:-0}"
SKIP_CLIENTS="${SKIP_CLIENTS:-0}"
SKIP_SLASH_COMMANDS="${SKIP_SLASH_COMMANDS:-0}"
SKIP_APP="${SKIP_APP:-0}"
KEEP_LEGACY="${KEEP_LEGACY:-0}"

if ! command -v uv >/dev/null 2>&1; then
  echo "Error: 'uv' is required but was not found on PATH." >&2
  echo "Install it via: brew install uv   (or https://docs.astral.sh/uv/)" >&2
  exit 1
fi

VW_VERSION="$(defaults read "$VW_APP_PLIST" CFBundleShortVersionString 2>/dev/null || true)"
echo "Vectorworks 2026    : ${VW_VERSION:-not found in /Applications}"
echo "Plugin tested on    : 2026 Update 4 (Build $VW_TESTED_BUILD)"
echo "Vectorworks folder  : $VW_USER_DIR"
if [[ -n "$VW_VERSION" && "$VW_VERSION" != *"$VW_TESTED_BUILD"* ]]; then
  echo "Note: the plugin has not been tested on this build. Run the smoke test after restarting Vectorworks."
fi
echo ""
echo "This installer will:"
echo "  - install the plugin in $VW_PLUGINS_DIR"
echo "  - install the server and runtime in $HOME/.vectorworks-mcp"
if [[ "$SKIP_APP" != "1" ]]; then
  echo "  - install 'D-DOCK Studio Panel.app' in /Applications (or ~/Applications)"
fi
if [[ "$SKIP_CLIENTS" != "1" ]]; then
  echo "  - add 'vectorworks' to the Antigravity, Claude Desktop and Claude Code settings (backups are kept)"
  if [[ "$KEEP_LEGACY" != "1" ]]; then
    echo "  - retire the old bridge: remove 'vwx-bridge' from the Claude Desktop settings and move vwx-sync.vsm"
    echo "    to $HOME/.vectorworks-mcp/backups   (to keep them: KEEP_LEGACY=1)"
  fi
fi
echo ""

PLUGIN_SRC=""
if [[ "$SKIP_PLUGIN_BUILD" != "1" ]]; then
  echo "==> [1/8] Building Vectorworks 2026 C++ MCP plugin ($PLUGIN_DIR)"
  if [[ "$UNIVERSAL" == "1" ]]; then
    make -C "$PLUGIN_DIR" UNIVERSAL=1 verify
  else
    make -C "$PLUGIN_DIR" verify
  fi
  PLUGIN_SRC="$PLUGIN_DIR/build/$BUNDLE_NAME"
else
  echo "==> [1/8] Skipping C++ plugin build (SKIP_PLUGIN_BUILD=1)"
  if [[ -d "$PLUGIN_DIR/build/$BUNDLE_NAME" ]]; then
    PLUGIN_SRC="$PLUGIN_DIR/build/$BUNDLE_NAME"
    echo "    Using built plugin: $PLUGIN_SRC"
  elif [[ -d "$REPO_ROOT/$BUNDLE_NAME" ]]; then
    PLUGIN_SRC="$REPO_ROOT/$BUNDLE_NAME"
    echo "    Using pre-staged plugin: $PLUGIN_SRC"
  elif [[ -d "$VW_PLUGINS_DIR/$BUNDLE_NAME" ]]; then
    PLUGIN_SRC=""
    echo "    Using already-installed plugin: $VW_PLUGINS_DIR/$BUNDLE_NAME"
  else
    echo "Error: SKIP_PLUGIN_BUILD=1 was set, but $BUNDLE_NAME was not found in:" >&2
    echo "  - $PLUGIN_DIR/build/$BUNDLE_NAME" >&2
    echo "  - $REPO_ROOT/$BUNDLE_NAME" >&2
    echo "  - $VW_PLUGINS_DIR/$BUNDLE_NAME" >&2
    echo "Unzip the release $BUNDLE_NAME into $REPO_ROOT/ (or $VW_PLUGINS_DIR/) or run without SKIP_PLUGIN_BUILD=1." >&2
    exit 1
  fi
fi

echo "==> [2/8] Installing $BUNDLE_NAME into $VW_PLUGINS_DIR"
mkdir -p "$VW_PLUGINS_DIR"
if [[ -n "$PLUGIN_SRC" ]]; then
  rm -rf "$VW_PLUGINS_DIR/$BUNDLE_NAME"
  ditto "$PLUGIN_SRC" "$VW_PLUGINS_DIR/$BUNDLE_NAME"
fi
codesign -vv --deep --strict "$VW_PLUGINS_DIR/$BUNDLE_NAME"
echo "    Installed: $VW_PLUGINS_DIR/$BUNDLE_NAME"
if [[ -f "$VW_PLUGINS_DIR/$BUNDLE_NAME/Contents/Resources/runtime_dir.txt" ]]; then
  echo "    Runtime dir: $(cat "$VW_PLUGINS_DIR/$BUNDLE_NAME/Contents/Resources/runtime_dir.txt")"
fi

echo "==> [3/8] Deploying embedded VW Python 3.9 runtime into $RUNTIME_VW_DIR"
mkdir -p "$RUNTIME_VW_DIR"
rm -rf "$RUNTIME_VW_DIR"
ditto "$VW_RUNTIME_SRC" "$RUNTIME_VW_DIR"
find "$RUNTIME_VW_DIR" -name '__pycache__' -type d -exec rm -rf {} +
find "$RUNTIME_VW_DIR" -name '*.py[cod]' -type f -delete
echo "    Deployed: $RUNTIME_VW_DIR"

echo "==> [4/8] Syncing dev Python environment via uv ($MCP_DIR)"
(cd "$MCP_DIR" && uv sync --dev --extra excel)

echo "==> [5/8] Installing standalone non-editable MCP server into $RUNTIME_SERVER_DIR (outside ~/Desktop for macOS TCC)"
mkdir -p "$RUNTIME_SERVER_DIR"
rm -rf "$RUNTIME_SERVER_DIR/src" "$RUNTIME_SERVER_DIR/pyproject.toml" "$RUNTIME_SERVER_DIR/uv.lock"
cp "$MCP_DIR/pyproject.toml" "$RUNTIME_SERVER_DIR/pyproject.toml"
if [[ -f "$MCP_DIR/uv.lock" ]]; then
  cp "$MCP_DIR/uv.lock" "$RUNTIME_SERVER_DIR/uv.lock"
fi
ditto "$MCP_DIR/src" "$RUNTIME_SERVER_DIR/src"
find "$RUNTIME_SERVER_DIR/src" -name '__pycache__' -type d -exec rm -rf {} +
(cd "$RUNTIME_SERVER_DIR" && uv sync --no-dev --extra excel --no-editable --reinstall-package vectorworks-mcp)
echo "    Standalone binary: $RUNTIME_SERVER_DIR/.venv/bin/vectorworks-mcp"

if [[ "$SKIP_CLIENTS" != "1" ]]; then
  echo "==> [6/8] Registering 'vectorworks' MCP server in Antigravity, Claude Desktop, and Claude Code"
  CLEANUP_FLAG=""
  if [[ "$KEEP_LEGACY" != "1" ]]; then
    CLEANUP_FLAG="--cleanup-legacy"
  fi
  "$RUNTIME_SERVER_DIR/.venv/bin/python" "$REPO_ROOT/scripts/configure_clients.py" \
    --clients antigravity,claude-desktop,claude-code --plugins-dir "$VW_PLUGINS_DIR" $CLEANUP_FLAG
else
  echo "==> [6/8] Skipping MCP client registration (SKIP_CLIENTS=1)"
fi

if [[ "$SKIP_SLASH_COMMANDS" != "1" ]]; then
  echo "==> [7/8] Installing Studio Slash Commands & Antigravity Workflows Skill"
  "$RUNTIME_SERVER_DIR/.venv/bin/python" "$REPO_ROOT/scripts/install_slash_commands.py" \
    --targets claude-code,antigravity
else
  echo "==> [7/8] Skipping slash command installation (SKIP_SLASH_COMMANDS=1)"
fi

if [[ "$SKIP_APP" != "1" ]]; then
  echo "==> [8/8] Installing 'D-DOCK Studio Panel.app' into /Applications (or ~/Applications)"
  "$RUNTIME_SERVER_DIR/.venv/bin/python" "$REPO_ROOT/scripts/package_studio_panel.py" --install-app
else
  echo "==> [8/8] Skipping Studio Panel app installation (SKIP_APP=1)"
fi

echo ""
echo "Files installed. Whether Vectorworks loads the plugin is only known after a restart."
echo "Next steps:"
echo "  1. Quit Vectorworks 2026 with Cmd+Q, reopen it, and open a drawing."
echo "  2. Launch 'D-DOCK Studio Panel' from Applications or Spotlight (opens http://127.0.0.1:8766)."
echo "  3. Verify live connection:"
echo "     $RUNTIME_SERVER_DIR/.venv/bin/python $REPO_ROOT/scripts/smoke_test.py"
