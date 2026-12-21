"""Complexity-based AI Model Router for Vectorworks Drawing Automation.

Routes drawing requests across 3 tiers based on task complexity:
  - Tier 0 (`deterministic`): Zero-LLM direct `vw_runtime` commands (free, instant).
  - Tier 1 (`fast`): Lightweight/fast LLM (Gemini Flash, Claude Haiku, GPT-4.1-mini, Ollama 7B).
  - Tier 2 (`pro`): Deep reasoning LLM (Gemini Pro, Claude Sonnet/Opus, GPT-4.1, Ollama 32B).

Strictly stdlib-only (uses `urllib.request`) and never executes arbitrary Python;
all LLM output is parsed as a validated JSON `draw_batch` operation list.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .client import VWBridgeError, get_client
from .standards import guard_reserved_layers

PROVIDERS: dict[str, dict[str, Any]] = {
    "gemini": {
        "label": "Google Gemini",
        "env_vars": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        "fast_model": "gemini-2.5-flash",
        "pro_model": "gemini-2.5-pro",
        "requires_key": True,
    },
    "anthropic": {
        "label": "Anthropic Claude",
        "env_vars": ("ANTHROPIC_API_KEY",),
        "fast_model": "claude-haiku-4-5",
        "pro_model": "claude-sonnet-4-6",
        "requires_key": True,
    },
    "openai": {
        "label": "OpenAI",
        "env_vars": ("OPENAI_API_KEY",),
        "fast_model": "gpt-4.1-mini",
        "pro_model": "gpt-4.1",
        "requires_key": True,
    },
    "ollama": {
        "label": "Local Ollama (On-Device)",
        "env_vars": (),
        "fast_model": "qwen2.5-coder:7b",
        "pro_model": "qwen2.5-coder:32b",
        "requires_key": False,
        "base_url": "http://127.0.0.1:11434",
    },
}

ALLOWED_DRAW_OPS = frozenset({
    "line",
    "rectangle",
    "circle",
    "rounded_rectangle",
    "oval",
    "arc",
    "polyline",
    "text",
    "wall",
    "extrude",
    "slab",
    "symbol",
})

_DETERMINISTIC_PATTERNS: list[tuple[re.Pattern[str], str, str, dict[str, Any]]] = [
    (re.compile(r"\b(auto[\s\-]?dim|dimension all|dimension viewport|dimension layer)\b", re.I), "auto_dimension", "Auto-Dimensioning", {"mode": "viewports", "detail_level": "rooms", "dry_run": True}),
    (re.compile(r"\b(auto[\s\-]?tag|tag all (ffe|furniture|lighting|walls|plinths|electrical))\b", re.I), "auto_tag_elements", "Auto-Tag Elements", {"categories": ["furniture", "lighting", "walls", "plinths", "electrical"], "dry_run": True}),
    (re.compile(r"\b(health check|model health|audit model)\b", re.I), "health_check", "Model Health Check", {}),
    (re.compile(r"\b(update (all )?viewports?|refresh viewports?)\b", re.I), "update_viewports", "Update Viewports", {}),
    (re.compile(r"\b(ffe schedule|furniture schedule|count furniture)\b", re.I), "ffe_schedule", "FF&E Schedule", {"include_2d_geometry": True}),
    (re.compile(r"\b(record qa|audit records?|blank fields?)\b", re.I), "record_qa_audit", "Record QA Audit", {}),
]

_PRO_SPATIAL_RE = re.compile(
    r"\b(test[\s\-]?fit|layout|space plan|floor\s?plan|master\s?plan|zoning|circulation|corridor|aisle|"
    r"workstations?|open office|meeting rooms?|boardroom|pantry|multiple rooms?|entire floor)\b",
    re.I,
)
_PRO_CODE_RE = re.compile(
    r"\b(wheelchair|ada|accessible|accessibility|clearance|clearances|egress|fire|building code|nen\s?2580|boma|ipms|turning circle|acoustic|ergonomic)\b",
    re.I,
)
_PRO_3D_BIM_RE = re.compile(
    r"\b(3d|extrude|slab|millwork|joinery|cabinetry|countertop|kitchen|custom millwork|"
    r"banquette|credenza|wardrobe|bookcase|plinth|carcass|stair|ceiling|soffit|partition wall|curtain wall|ifc|bim|elevation|section)\b",
    re.I,
)
_PRO_VERIFY_RE = re.compile(
    r"\b(verify|visual(ly)?|screenshot|capture|iterate|optimize|avoid overlap|collision|check fit|align with existing|match existing)\b",
    re.I,
)
_SIMPLE_DRAW_RE = re.compile(
    r"\b(draw|create|add|place|insert|make|sketch|put)\b",
    re.I,
)


def config_file_path() -> Path:
    env = os.environ.get("VW_MCP_AI_CONFIG_PATH", "").strip()
    if env:
        return Path(env).expanduser()
    return Path.home() / ".vectorworks-mcp" / "ai_router_config.json"


def _read_raw_config() -> dict[str, Any]:
    path = config_file_path()
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _detect_default_provider(raw_cfg: dict[str, Any]) -> str:
    chosen = str(raw_cfg.get("provider") or "").strip().lower()
    if chosen in PROVIDERS:
        return chosen
    for prov in ("gemini", "anthropic", "openai"):
        if _resolve_api_key(prov, raw_cfg):
            return prov
    return "gemini"


def _resolve_api_key(provider: str, raw_cfg: dict[str, Any]) -> str:
    meta = PROVIDERS.get(provider, {})
    keys_map = raw_cfg.get("api_keys") if isinstance(raw_cfg.get("api_keys"), dict) else {}
    stored = str(keys_map.get(provider) or "").strip()
    if stored:
        return stored
    for ev in meta.get("env_vars", ()):
        val = os.environ.get(ev, "").strip()
        if val:
            return val
    return ""


def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 6:
        return "••••"
    return "••••" + key[-4:]


def get_router_config() -> dict[str, Any]:
    """Return safe public AI Router configuration (never exposes raw API keys)."""
    raw = _read_raw_config()
    provider = _detect_default_provider(raw)
    meta = PROVIDERS[provider]
    models_cfg = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    p_models = models_cfg.get(provider) if isinstance(models_cfg.get(provider), dict) else {}

    fast_model = str(p_models.get("fast") or meta["fast_model"]).strip()
    pro_model = str(p_models.get("pro") or meta["pro_model"]).strip()
    ollama_url = str(raw.get("ollama_url") or PROVIDERS["ollama"]["base_url"]).strip()

    provider_status: dict[str, dict[str, Any]] = {}
    for pname, pmeta in PROVIDERS.items():
        k = _resolve_api_key(pname, raw)
        pm = models_cfg.get(pname) if isinstance(models_cfg.get(pname), dict) else {}
        provider_status[pname] = {
            "id": pname,
            "label": pmeta["label"],
            "requires_key": bool(pmeta.get("requires_key", True)),
            "configured": (not pmeta.get("requires_key", True)) or bool(k),
            "key_mask": _mask_key(k),
            "fast_model": str(pm.get("fast") or pmeta["fast_model"]),
            "pro_model": str(pm.get("pro") or pmeta["pro_model"]),
        }

    return {
        "provider": provider,
        "fast_model": fast_model,
        "pro_model": pro_model,
        "pro_threshold": int(raw.get("pro_threshold", 60)),
        "ollama_url": ollama_url,
        "configured": provider_status[provider]["configured"],
        "providers": provider_status,
    }


def save_router_config(updates: dict[str, Any]) -> dict[str, Any]:
    """Persist AI Router provider/model/key settings with 0600 permissions."""
    raw = _read_raw_config()
    if "provider" in updates and str(updates["provider"]).strip().lower() in PROVIDERS:
        raw["provider"] = str(updates["provider"]).strip().lower()
    prov = _detect_default_provider(raw)

    models_cfg = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    p_models = models_cfg.get(prov) if isinstance(models_cfg.get(prov), dict) else {}
    if updates.get("fast_model"):
        p_models["fast"] = str(updates["fast_model"]).strip()[:100]
    if updates.get("pro_model"):
        p_models["pro"] = str(updates["pro_model"]).strip()[:100]
    models_cfg[prov] = p_models
    raw["models"] = models_cfg

    if updates.get("pro_threshold") is not None:
        try:
            raw["pro_threshold"] = max(35, min(90, int(updates["pro_threshold"])))
        except (TypeError, ValueError):
            pass

    if updates.get("ollama_url"):
        raw["ollama_url"] = str(updates["ollama_url"]).strip()[:200]

    if "api_key" in updates:
        keys_map = raw.get("api_keys") if isinstance(raw.get("api_keys"), dict) else {}
        new_key = str(updates.get("api_key") or "").strip()
        if new_key:
            keys_map[prov] = new_key
        elif updates.get("clear_api_key"):
            keys_map.pop(prov, None)
        raw["api_keys"] = keys_map

    path = config_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return get_router_config()


def classify_drawing_task(
    prompt: str,
    *,
    mode: str = "auto",
    scene_object_count: int = 0,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Score drawing task complexity (0–100) and pick the optimal execution tier & AI model."""
    text = str(prompt or "").strip()
    cfg = config or get_router_config()
    prov = cfg["provider"]
    pro_thresh = int(cfg.get("pro_threshold", 60))
    req_mode = str(mode or "auto").strip().lower()
    if req_mode not in ("auto", "deterministic", "fast", "pro"):
        req_mode = "auto"

    reasons: list[str] = []
    det_match: tuple[str, str, dict[str, Any]] | None = None

    # Check Tier 0 deterministic match (only if prompt isn't ALSO asking for custom spatial design)
    has_spatial = bool(_PRO_SPATIAL_RE.search(text))
    has_draw_verb = bool(_SIMPLE_DRAW_RE.search(text))
    for pat, cmd_name, cmd_label, cmd_args in _DETERMINISTIC_PATTERNS:
        if pat.search(text) and not (has_spatial and has_draw_verb):
            det_match = (cmd_name, cmd_label, dict(cmd_args))
            break

    if det_match and req_mode in ("auto", "deterministic"):
        return {
            "score": 12,
            "tier": "deterministic",
            "tier_label": "Tier 0 · Direct Engine (No LLM)",
            "provider": "vw_runtime",
            "model": f"vw_runtime.{det_match[0]}",
            "recommended_subagent_model": "none",
            "estimated_cost": "Free (0 tokens)",
            "reasons": [f"Matches built-in deterministic studio tool: {det_match[1]}"],
            "deterministic_command": {"command": det_match[0], "label": det_match[1], "args": det_match[2]},
            "override": req_mode != "auto",
        }

    score = 26  # Base score for natural-language drawing task (Tier 1 Fast)
    if not text:
        score = 10
        reasons.append("Empty prompt")

    # 1. Spatial / multi-room / test-fit complexity
    spatial_hits = _PRO_SPATIAL_RE.findall(text)
    if spatial_hits:
        pts = min(32, 22 + 5 * (len(spatial_hits) - 1))
        score += pts
        reasons.append(f"Spatial layout / multi-zone planning (+{pts})")

    # 2. Architectural codes / clearances / accessibility
    code_hits = _PRO_CODE_RE.findall(text)
    if code_hits:
        pts = min(24, 16 + 4 * (len(code_hits) - 1))
        score += pts
        reasons.append(f"Clearance / building standard constraints (+{pts})")

    # 3. 3D / BIM / custom millwork / parametric elements
    bim_hits = _PRO_3D_BIM_RE.findall(text)
    if bim_hits:
        pts = min(20, 14 + 3 * (len(bim_hits) - 1))
        score += pts
        reasons.append(f"3D / BIM / custom joinery geometry (+{pts})")

    # 4. Visual verification / optimization / iteration
    if _PRO_VERIFY_RE.search(text):
        score += 15
        reasons.append("Iterative optimization / visual verification (+15)")

    # 5. Quantitative scale (e.g., "24 desks", "16 chairs", multi-clause instructions)
    nums = [int(n) for n in re.findall(r"\b(\d{1,3})\s+(?:desks?|chairs?|workstations?|tables?|rooms?|lights?|fixtures?|cabinets?|walls?)\b", text, re.I)]
    if nums and max(nums) >= 8:
        score += 12
        reasons.append(f"High element count ({max(nums)} items) (+12)")

    clauses = len(re.findall(r"\b(and then|then|with|plus|also|while keeping|ensuring)\b|[,;\n]", text, re.I))
    if clauses >= 3 or len(text) >= 180:
        score += 10
        reasons.append("Multi-step chained requirements (+10)")

    # 6. Scene density context from Vectorworks
    if scene_object_count >= 350:
        score += 10
        reasons.append(f"Dense target layer ({scene_object_count} existing objects) (+10)")

    score = max(0, min(100, score))
    if not reasons:
        reasons.append("Single-step geometric drafting request")

    if req_mode == "fast":
        tier = "fast"
    elif req_mode == "pro":
        tier = "pro"
    else:
        tier = "pro" if score >= pro_thresh else "fast"

    if tier == "pro":
        model = cfg["pro_model"]
        tier_label = "Tier 2 · Pro Reasoning"
        cost_lbl = "High Reasoning"
        sub_model = "pro"
    else:
        model = cfg["fast_model"]
        tier_label = "Tier 1 · Fast Drafting"
        cost_lbl = "Fast & Low Cost"
        sub_model = "flash"

    return {
        "score": score,
        "tier": tier,
        "tier_label": tier_label,
        "provider": prov,
        "model": model,
        "recommended_subagent_model": sub_model,
        "estimated_cost": cost_lbl,
        "reasons": reasons,
        "deterministic_command": None,
        "override": req_mode != "auto",
    }


def _extract_json_block(raw_text: str) -> dict[str, Any]:
    """Parse JSON object from LLM response (tolerating markdown ```json fences)."""
    txt = (raw_text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, re.S)
    if m:
        txt = m.group(1)
    else:
        start = txt.find("{")
        end = txt.rfind("}")
        if start != -1 and end > start:
            txt = txt[start : end + 1]
    parsed = json.loads(txt)
    if not isinstance(parsed, dict):
        raise ValueError("Model did not return a JSON object.")
    return parsed


def _build_drawing_system_prompt(layer: str, units: str, symbols: list[str]) -> str:
    sym_sample = ", ".join(symbols[:40]) if symbols else "(none loaded)"
    return (
        "You are an expert Vectorworks 2026 architectural & interior CAD drafting planner.\n"
        "Convert the user's request into a STRICT JSON object with this schema:\n"
        '{\n'
        '  "summary": "1-sentence description of what will be drawn",\n'
        '  "ops": [\n'
        '    {"op": "wall", "x1": 0, "y1": 0, "x2": 5000, "y2": 0, "thickness": 150, "height": 2800, "class": "22 INNER WALL-new"},\n'
        '    {"op": "rectangle", "x1": 500, "y1": 500, "x2": 2100, "y2": 1300, "class": "82 STANDARD FURNITURE-new furniture"},\n'
        '    {"op": "circle", "cx": 3000, "cy": 2000, "radius": 600, "class": "82 STANDARD FURNITURE-new furniture"},\n'
        '    {"op": "text", "x": 1300, "y": 900, "text": "DESK 01", "size_pt": 8, "class": "82 STANDARD FURNITURE-text & dimensions"}\n'
        '  ]\n'
        '}\n'
        f"Rules:\n"
        f"- Document units: {units}. Target layer: {layer}.\n"
        f"- Allowed op names ONLY: {', '.join(sorted(ALLOWED_DRAW_OPS))}.\n"
        f"- NEVER approximate circles or curves with polylines; use 'circle', 'arc', or 'rounded_rectangle'.\n"
        f"- MILLWORK & JOINERY ACCURACY: NEVER fake a millwork plan or vertical section with concentric\n"
        f"  perimeter offset rectangles. Always decompose into discrete butt-jointed panels: 18 mm gables &\n"
        f"  dividers ('06 DETAILS-multiplex V'), rebated 9 mm rear back panel (10 mm wall void), separate\n"
        f"  18-20 mm door/drawer fronts with 2-3 mm reveal gaps & 2 mm standoff, 100 mm recessed plinth with\n"
        f"  44 mm X-crossed timber framing battens ('06 DETAILS-hardwood'), 30 mm overhanging worktop\n"
        f"  ('06 DETAILS-nautural stone'), recessed shelves ('06 DETAILS-multiplex H'), and thin beyond/swing\n"
        f"  lines on '72 MILLWORK-new furniture'.\n"
        f"- Available symbol names in document: {sym_sample}.\n"
        f"- Return ONLY valid JSON — no prose before or after."
    )


def _http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int = 60) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Provider HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach AI provider ({url}): {exc.reason}") from exc


def _call_provider_for_plan(provider: str, model: str, sys_prompt: str, user_prompt: str) -> dict[str, Any]:
    raw_cfg = _read_raw_config()
    api_key = _resolve_api_key(provider, raw_cfg)

    if provider == "gemini":
        if not api_key:
            raise ValueError("Gemini API key not configured. Set GEMINI_API_KEY or save one in AI Router Settings.")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        resp = _http_post_json(
            url,
            {
                "system_instruction": {"parts": [{"text": sys_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
            },
            headers={},
        )
        cands = resp.get("candidates") or []
        parts = (((cands[0] if cands else {}).get("content") or {}).get("parts")) or []
        text = "".join(str(p.get("text") or "") for p in parts)
        return _extract_json_block(text)

    if provider == "anthropic":
        if not api_key:
            raise ValueError("Anthropic API key not configured. Set ANTHROPIC_API_KEY or save one in AI Router Settings.")
        resp = _http_post_json(
            "https://api.anthropic.com/v1/messages",
            {
                "model": model,
                "max_tokens": 4096,
                "temperature": 0.2,
                "system": sys_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            },
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        )
        blocks = resp.get("content") or []
        text = "".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
        return _extract_json_block(text)

    if provider == "openai":
        if not api_key:
            raise ValueError("OpenAI API key not configured. Set OPENAI_API_KEY or save one in AI Router Settings.")
        resp = _http_post_json(
            "https://api.openai.com/v1/chat/completions",
            {
                "model": model,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
            headers={"Authorization": f"Bearer {api_key}"},
        )
        choices = resp.get("choices") or []
        text = str(((choices[0] if choices else {}).get("message") or {}).get("content") or "")
        return _extract_json_block(text)

    if provider == "ollama":
        base = str(raw_cfg.get("ollama_url") or PROVIDERS["ollama"]["base_url"]).rstrip("/")
        resp = _http_post_json(
            f"{base}/api/chat",
            {
                "model": model,
                "stream": False,
                "format": "json",
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
            headers={},
            timeout=90,
        )
        text = str((resp.get("message") or {}).get("content") or "")
        return _extract_json_block(text)

    raise ValueError(f"Unsupported AI provider: {provider}")


def _validate_ops(ops: Any) -> list[dict[str, Any]]:
    if not isinstance(ops, list) or not ops:
        raise ValueError("AI plan returned no drawing operations.")
    clean: list[dict[str, Any]] = []
    for raw_op in ops[:250]:
        if not isinstance(raw_op, dict):
            continue
        kind = str(raw_op.get("op") or raw_op.get("type") or "").strip().lower()
        if kind not in ALLOWED_DRAW_OPS:
            continue
        item = dict(raw_op)
        item["op"] = kind
        clean.append(item)
    if not clean:
        raise ValueError("AI plan contained no valid allowed drawing operations.")
    return clean


def _demo_simulated_plan(prompt: str, route: dict[str, Any], layer: str) -> dict[str, Any]:
    """Generate a realistic sample drawing plan in --demo mode without calling external APIs."""
    if route["tier"] == "pro":
        return {
            "summary": f"Demo Pro spatial plan on '{layer}' for: {prompt[:90]}",
            "ops": [
                {"op": "wall", "x1": 0, "y1": 0, "x2": 6000, "y2": 0, "thickness": 150, "height": 2800, "class": "22 INNER WALL-new"},
                {"op": "wall", "x1": 6000, "y1": 0, "x2": 6000, "y2": 4500, "thickness": 150, "height": 2800, "class": "22 INNER WALL-new"},
                {"op": "wall", "x1": 6000, "y1": 4500, "x2": 0, "y2": 4500, "thickness": 150, "height": 2800, "class": "22 INNER WALL-new"},
                {"op": "wall", "x1": 0, "y1": 4500, "x2": 0, "y2": 0, "thickness": 150, "height": 2800, "class": "22 INNER WALL-new"},
                {"op": "rectangle", "x1": 1100, "y1": 1200, "x2": 4900, "y2": 2400, "class": "82 STANDARD FURNITURE-new furniture"},
                {"op": "circle", "cx": 1500, "cy": 800, "radius": 260, "class": "82 STANDARD FURNITURE-new furniture"},
                {"op": "circle", "cx": 3000, "cy": 800, "radius": 260, "class": "82 STANDARD FURNITURE-new furniture"},
                {"op": "circle", "cx": 4500, "cy": 800, "radius": 260, "class": "82 STANDARD FURNITURE-new furniture"},
                {"op": "text", "x": 3000, "y": 1800, "text": "PRO TEST-FIT ZONE (900mm CLEAR)", "size_pt": 9, "class": "82 STANDARD FURNITURE-text & dimensions"},
            ],
        }
    return {
        "summary": f"Demo Fast drafting plan on '{layer}' for: {prompt[:90]}",
        "ops": [
            {"op": "rectangle", "x1": 0, "y1": 0, "x2": 3200, "y2": 900, "class": "82 STANDARD FURNITURE-new furniture"},
            {"op": "text", "x": 1600, "y": 450, "text": "DRAFTED ELEMENT", "size_pt": 8, "class": "82 STANDARD FURNITURE-text & dimensions"},
        ],
    }


def execute_ai_draw(
    prompt: str,
    *,
    layer: str = "",
    mode: str = "auto",
    dry_run: bool = True,
    demo_mode: bool = False,
) -> dict[str, Any]:
    """Classify task complexity, select the optimal AI model/engine, plan, and optionally draw in VW."""
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        raise ValueError("Drawing prompt is required.")

    target_layer = str(layer or "").strip()
    if target_layer:
        guard = guard_reserved_layers(target_layer)
        if guard:
            raise ValueError(guard["error"]["message"])

    client = get_client()
    units = "mm"
    symbols: list[str] = []
    scene_count = 0

    try:
        hi = client.call_native("host_info", timeout_ms=6000)
        units = str(((hi.get("units") or {}).get("unit_mark")) or "mm")
    except VWBridgeError:
        pass
    try:
        li = client.run_command("list_layers", {"include_details": True}, wrap_undo=False, timeout_ms=8000)
        if not target_layer:
            act = str(li.get("active_layer") or "").strip()
            if act and not guard_reserved_layers(act):
                target_layer = act
        for lyr in (li.get("layers") or []):
            if lyr.get("name") == target_layer:
                scene_count = int(lyr.get("object_count") or 0)
                break
    except VWBridgeError:
        pass

    route = classify_drawing_task(clean_prompt, mode=mode, scene_object_count=scene_count)

    # Tier 0 — Deterministic built-in command (0 tokens!)
    if route["tier"] == "deterministic" and route.get("deterministic_command"):
        det = route["deterministic_command"]
        cmd_args = dict(det["args"])
        if "dry_run" in cmd_args:
            cmd_args["dry_run"] = bool(dry_run)
        if target_layer and det["command"] in ("auto_tag_elements",):
            cmd_args["layers"] = [target_layer]
        exec_res = None
        if not dry_run or cmd_args.get("dry_run") is True:
            exec_res = client.run_command(
                det["command"],
                args=cmd_args,
                undo_name=f"AI Router [Tier 0]: {det['label']}",
                wrap_undo=not dry_run,
                timeout_ms=60000,
            )
        return {
            "ok": True,
            "routing": route,
            "layer": target_layer,
            "dry_run": dry_run,
            "summary": f"Routed directly to built-in studio command `{det['command']}` (0 LLM tokens).",
            "ops": [],
            "result": exec_res,
        }

    # Tier 1 (Fast) or Tier 2 (Pro) — Structured JSON plan
    if demo_mode:
        plan = _demo_simulated_plan(clean_prompt, route, target_layer or "00-FP")
    else:
        try:
            si = client.run_command("list_symbols", {}, wrap_undo=False, timeout_ms=8000)
            symbols = [str(s.get("name") if isinstance(s, dict) else s) for s in (si.get("symbols") or [])][:40]
        except VWBridgeError:
            symbols = []
        sys_prompt = _build_drawing_system_prompt(target_layer or "Active Layer", units, symbols)
        plan = _call_provider_for_plan(route["provider"], route["model"], sys_prompt, clean_prompt)

    ops = _validate_ops(plan.get("ops"))
    summary = str(plan.get("summary") or f"Generated {len(ops)} drawing operations via {route['model']}").strip()

    exec_result = None
    if not dry_run:
        batch_args: dict[str, Any] = {"ops": ops}
        if target_layer:
            batch_args["layer"] = target_layer
        exec_result = client.run_command(
            "draw_batch",
            args=batch_args,
            undo_name=f"AI Draw [{route['tier'].upper()} · {route['model']}]",
            wrap_undo=True,
            timeout_ms=60000,
        )

    return {
        "ok": True,
        "routing": route,
        "layer": target_layer,
        "dry_run": dry_run,
        "summary": summary,
        "ops_count": len(ops),
        "ops": ops,
        "result": exec_result,
        "demo": demo_mode,
    }
