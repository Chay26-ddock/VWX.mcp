#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEV_BIN="$SCRIPT_DIR/../mcp_server/.venv/bin/vectorworks-mcp"
STANDALONE_BIN="$HOME/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp"

if [[ -x "$DEV_BIN" ]]; then
  BIN="$DEV_BIN"
elif [[ -x "$STANDALONE_BIN" ]]; then
  BIN="$STANDALONE_BIN"
else
  echo "Error: vectorworks-mcp is not installed yet."
  read -r -p "Press Enter to close..."
  exit 1
fi

PORT="${VW_MCP_DEMO_PORT:-8768}"
echo "Starting D/DOCK Studio Panel in SAFE DEMO PREVIEW MODE on port $PORT..."
echo "(No Vectorworks required; /api/python disabled; isolated temporary sandbox.)"
exec "$BIN" --demo --ui-host 0.0.0.0 --ui-port "$PORT" "$@"
