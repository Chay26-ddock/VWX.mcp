"""Model health tool (1): a read-only check of the open drawing with findings and scores."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .. import health
from . import safe_command

REPORT_DIR = Path.home() / ".vectorworks-mcp" / "reports"


def run_health_check(
    profile_path: str | None = None,
    layers: list[str] | None = None,
    max_objects: int = 30000,
    save_snapshot: bool = True,
    timeout_ms: int = 180000,
) -> dict[str, Any]:
    """Collect facts in Vectorworks, analyse them here. Returns the full report (or an error)."""
    try:
        profile = health.load_profile(profile_path)
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": {"code": "invalid_profile", "message": "could not read the profile: %s" % exc}}
    facts = safe_command("health_facts", {"fields": health.wanted_fields(profile), "layers": layers or [],
                                          "max_objects": max_objects}, wrap_undo=False, timeout_ms=timeout_ms)
    if not facts.get("ok", True) or "objects" not in facts:
        return facts if not facts.get("ok", True) else {"ok": False, "error": {
            "code": "bad_response", "message": "health_facts returned no objects"}}
    report = health.analyse(facts, profile)
    report["collect_s"] = facts.get("elapsed_s")
    if save_snapshot:
        report["since_last"] = health.save_snapshot(report)
    return {"ok": True, **report}


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_health_check(
        profile_path: str | None = None,
        layers: list[str] | None = None,
        max_findings: int = 60,
        include_schedules: bool = False,
        report_html: bool = False,
        save_snapshot: bool = True,
    ) -> dict[str, Any]:
        """Read-only model health check of the open drawing. Returns an overall score, a score and
        traffic light per category (spatial & coordinates, geometry hygiene, walls & openings,
        data & naming, file size & resources), and findings (severity, title, detail, object
        uuids, layers, classes), most severe first. Checks include objects far from the origin,
        overlapping or broken Spaces, unevenly scaled symbols, zero-size objects, short walls,
        exact duplicates, doors/windows not in a wall, wall ends that stop short or meet a wall on
        another layer, identical groups that could be a symbol, class 'None', class/layer naming,
        duplicate marks, placeholder values, unused symbols and near-duplicate resources.
        Schedule completeness (rooms, doors, walls, FF&E, lighting) follows the studio profile:
        the default ships with the server, ~/.vectorworks-mcp/health-profile.json or
        `profile_path` override it. `include_schedules` returns the completeness tables row by
        row; `report_html` also writes an HTML report and returns its path. Use
        vw_select_objects with a finding's uuids to show it to the designer. Changes nothing."""
        res = run_health_check(profile_path, layers, save_snapshot=save_snapshot)
        if not res.get("ok"):
            return res
        if report_html:
            REPORT_DIR.mkdir(parents=True, exist_ok=True)
            out = REPORT_DIR / ("health-%s.html" % time.strftime("%Y%m%d-%H%M%S"))
            out.write_text(health.to_html(res), encoding="utf-8")
            res["report_path"] = str(out)
        findings = res["findings"]
        res["findings"] = findings[:max_findings]
        if len(findings) > max_findings:
            res["findings_omitted"] = len(findings) - max_findings
        if not include_schedules:
            res["schedules"] = [{k: v for k, v in s.items() if k != "rows"} for s in res["schedules"]]
        return res

    return tools
