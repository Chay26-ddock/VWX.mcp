# Vectorworks 2026 MCP — AI Assistant Onboarding & Rules

## When a User Just Cloned / Copied This Repo and Asks How to Install or Get Started

Give them **only these 4 steps** (keep it short, offer to run steps 1–2 for them if you have terminal access):

1. **Install `uv` (one-time, skip if already installed):**
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
2. **Run the one-command installer** from this repo folder:
   - **Most users (pre-built plugin — no Vectorworks SDK required):** place `VectorworksMCP.vwlibrary` in this folder if provided separately, then run:
     ```bash
     SKIP_PLUGIN_BUILD=1 bash scripts/install.sh
     ```
   - **Developers with the Vectorworks 2026 C++ SDK:**
     ```bash
     bash scripts/install.sh
     ```
   *(Installs the VW 2026 plugin, runtime, MCP server, **`D-DOCK Studio Panel.app`** in `/Applications`, and auto-registers `vectorworks` in Claude Desktop, Claude Code, and Antigravity.)*
3. **Restart Vectorworks 2026** and **restart your AI app** (Claude / Antigravity / Cursor) so the `vectorworks` MCP tools load.
4. **Launch & start working:**
   - **Studio Panel App:** open **`D-DOCK Studio Panel`** from **Applications** or **Spotlight** (opens `http://127.0.0.1:8766`; toggle **Simple | BIM** at the top of the sidebar). *(Or double-click `scripts/Vectorworks Control Panel.command`.)*
   - **Test in AI chat:** ask *"Ping Vectorworks and summarize the active drawing"* (or run `~/.vectorworks-mcp/server/.venv/bin/python scripts/smoke_test.py`).
   - **No Vectorworks installed? (Read-only Demo Sandbox):**
     ```bash
     cd mcp_server && uv sync && .venv/bin/vectorworks-mcp --demo
     ```

---

## Core Project Rules for AI Assistants

- **Never write to or delete on `00 Existing Situation`** (externally referenced base layer).
- **Accurate Millwork & Joinery Sections:** read `CLAUDE_MILLWORK_GUIDE.md` — **never** fake millwork sections by offsetting a 3D bounding box. Use `vw_inspect_millwork_3d`, `vw_section_from_3d`, and `vw_draw_millwork_section`.
- **True geometry & annotation-space dimensions:** use native circles/arcs/rounded rects and snap viewport dimensions via `vw_draw_dimensions(viewport=..., require_geometry=True)`.
- **Runtime constraints:** `vw_runtime/*.py` must stay Python 3.9.2 compatible and stdlib-only; never overwrite a user's existing `~/.vectorworks-mcp/vw_runtime/dispatcher.py` when hot-syncing runtime files.
- **Control Panel UI:** `mcp_server/src/vectorworks_mcp/ui_parts/` must stay zero-CDN (no `http://`, `https://`, or `cdn.` strings) and monochrome (black, white, shades of grey) apart from the red accent (`--accent`: `#D92D20` light, `#F04438` dark) — no other colours.
- **Run tests before committing:** `mcp_server/.venv/bin/pytest mcp_server/tests -q`.
