#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STANDALONE_BIN="$HOME/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp"
DEV_BIN="$SCRIPT_DIR/../mcp_server/.venv/bin/vectorworks-mcp"

if [[ -x "$STANDALONE_BIN" ]]; then
  BIN="$STANDALONE_BIN"
elif [[ -x "$DEV_BIN" ]]; then
  BIN="$DEV_BIN"
else
  echo "Error: vectorworks-mcp is not installed yet."
  echo "Run: SKIP_PLUGIN_BUILD=1 \"$SCRIPT_DIR/install.sh\""
  read -r -p "Press Enter to close..."
  exit 1
fi

echo "Starting Vectorworks Studio Control Panel..."
echo "(Close this Terminal window or press Ctrl+C when finished.)"
exec "$BIN" --ui "$@"
