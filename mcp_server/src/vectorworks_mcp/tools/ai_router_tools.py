"""Complexity-based AI Model Router MCP tools (3 tools).

Allows MCP clients and agents to classify drawing task complexity (Tier 0
deterministic vs. Tier 1 Fast vs. Tier 2 Pro Reasoning), configure routing
models/providers, and execute complexity-routed structured drawing plans.
"""
from __future__ import annotations

from typing import Any

from .. import ai_router as AR


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_classify_complexity(
        prompt: str,
        mode: str = "auto",
        scene_object_count: int = 0,
    ) -> dict[str, Any]:
        """Score a Vectorworks drawing/automation prompt (0-100) and select the optimal model tier:
        - Tier 0 (`deterministic`): zero-LLM direct `vw_runtime` engine (free, instant)
        - Tier 1 (`fast`): lightweight drafting model (Gemini Flash / Claude Haiku / GPT-4.1-mini / Ollama 7B)
        - Tier 2 (`pro`): deep spatial reasoning model (Gemini Pro / Claude Sonnet / GPT-4.1 / Ollama 32B)

        Also returns `recommended_subagent_model` ('none', 'flash', or 'pro') so host agents
        can delegate to the right model tier automatically.
        """
        return {"ok": True, **AR.classify_drawing_task(prompt, mode=mode, scene_object_count=scene_object_count)}

    @tool
    def vw_ai_router_config(
        provider: str = "",
        fast_model: str = "",
        pro_model: str = "",
        pro_threshold: int | None = None,
        ollama_url: str = "",
    ) -> dict[str, Any]:
        """Inspect or update the complexity-based AI Model Router settings (provider, fast/pro models,
        and score threshold). Omit all arguments to read current settings. Never exposes raw API keys.
        """
        updates: dict[str, Any] = {}
        if provider.strip():
            updates["provider"] = provider.strip()
        if fast_model.strip():
            updates["fast_model"] = fast_model.strip()
        if pro_model.strip():
            updates["pro_model"] = pro_model.strip()
        if pro_threshold is not None:
            updates["pro_threshold"] = pro_threshold
        if ollama_url.strip():
            updates["ollama_url"] = ollama_url.strip()
        cfg = AR.save_router_config(updates) if updates else AR.get_router_config()
        return {"ok": True, **cfg}

    @tool
    def vw_ai_draw(
        prompt: str,
        layer: str = "",
        mode: str = "auto",
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Automatically classify task complexity, pick the right AI model (or Tier 0 direct engine),
        generate a validated structured `draw_batch` plan, and execute in Vectorworks in one undo step
        when `dry_run=False`. Defaults to `dry_run=True` for safe preview. Never touches `00 Existing Situation`.
        """
        try:
            return AR.execute_ai_draw(prompt, layer=layer, mode=mode, dry_run=dry_run)
        except Exception as exc:
            return {"ok": False, "error": {"code": "ai_router_error", "message": str(exc)}}

    return tools
