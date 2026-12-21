"""Project planning tools (4): a task tracker (.xlsx, the master) linked to the open drawing."""

from __future__ import annotations

from typing import Any

from .. import planning
from . import safe_command


def _facts() -> dict[str, Any]:
    facts = safe_command("planning_facts", {}, timeout_ms=60000)
    if facts.get("ok", True) and "sheets" not in facts:
        return {"ok": False, "error": {"code": "bad_response", "message": "planning_facts returned no sheets"}}
    return facts


def _err(exc: Exception, code: str = "invalid_params") -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": str(exc)}}


def run_status(tracker: str | None = None, sheet: str | None = None, groups: list[str] | None = None,
               codes: list[str] | None = None, use_drawing: bool = True) -> dict[str, Any]:
    """The planning for the open drawing: its linked tracker (or `tracker`), joined with what
    the drawing contains. Read-only."""
    facts = _facts() if use_drawing else None
    if facts is not None and not facts.get("ok", True):
        if tracker:
            facts = None  # Vectorworks not reachable: still show the tracker
        else:
            return facts
    doc = (facts or {}).get("doc")
    link = planning.get_link(doc) if doc else None
    if tracker:
        link = {"tracker": tracker, "sheet": sheet, "groups": groups or [], "codes": codes or []}
    if not link:
        return {"ok": True, "linked": False, "doc": doc,
                "message": "No tracker is linked to this drawing yet."}
    try:
        t = planning.read_tracker(link["tracker"], link.get("sheet"))
    except (ValueError, OSError) as exc:
        return {**_err(exc, "tracker_unreadable"), "link": link, "doc": doc}
    res = planning.plan(t, facts, link)
    return {"ok": True, "linked": True, "link": link, "drawing_connected": facts is not None, **res}


def run_link(tracker: str, sheet: str | None = None, groups: list[str] | None = None,
             codes: list[str] | None = None) -> dict[str, Any]:
    facts = _facts()
    if not facts.get("ok", True):
        return facts
    try:
        link = planning.set_link(facts.get("doc") or {}, tracker, sheet, groups, codes)
    except (ValueError, OSError) as exc:
        return _err(exc)
    return {"ok": True, "doc": facts.get("doc"), "link": link}


def run_unlink() -> dict[str, Any]:
    facts = _facts()
    if not facts.get("ok", True):
        return facts
    return {"ok": True, "removed": planning.remove_link(facts.get("doc") or {})}


def run_write_back(updates: list[dict[str, Any]], tracker: str | None = None,
                   sheet: str | None = None) -> dict[str, Any]:
    if not tracker:
        facts = _facts()
        if not facts.get("ok", True):
            return facts
        link = planning.get_link(facts.get("doc"))
        if not link:
            return _err(ValueError("no tracker is linked to this drawing"))
        tracker, sheet = link["tracker"], link.get("sheet")
    try:
        if not sheet:
            sheet = planning.read_tracker(tracker)["sheet"]
        res = planning.write_back(tracker, sheet, updates)
    except PermissionError as exc:
        return _err(exc, "file_in_use")
    except (ValueError, OSError) as exc:
        return _err(exc)
    return {"ok": True, "tracker": tracker, **res}


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_planning_status(
        tracker: str | None = None,
        sheet: str | None = None,
        groups: list[str] | None = None,
        codes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Project planning for the open drawing, read from the team's task tracker (.xlsx; the
        tracker stays the master). Uses the tracker linked to this drawing file
        (vw_planning_link), or `tracker` for a one-off look. One line per asset (code such as
        R.C.01, name, group, batch, handover date, freeze, model check, handover to drafter,
        drawing progress / status, review status, notes) with: `state` ready / blocked
        (`blocked_by` says why: freeze, model check, not handed over) / on hold; `days_left` to
        the handover date; `drawing`: sheet layers, viewports (and how many are out of date),
        design layers and symbols whose names contain the code; `suggest`: a Drawing Progress the
        drawing supports when it is ahead of the tracker (only 'In Progress', never 'Complete').
        Also `batches` (counts per batch), `in_drawing_not_in_tracker` and tracker `warnings`
        (missing dates or names, duplicate or odd codes). Codes match loosely: R.C.01 = R.C.1 =
        R-C-01, and a variant B.C.1.A counts for B.C.1. Changes nothing."""
        return run_status(tracker, sheet, groups, codes)

    @tool
    def vw_planning_link(
        tracker: str,
        sheet: str | None = None,
        groups: list[str] | None = None,
        codes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Link a task tracker (.xlsx) to the open drawing file, so its planning comes back when
        the file is opened again. `groups` (group letters or names, e.g. ["R", "B"] or
        ["Reception"]) or `codes` limit the drawing to part of the tracker; empty = all assets.
        Stored on this computer in ~/.vectorworks-mcp/planning/links.json, keyed by the drawing's
        path (a moved file is found again by its name). Changes nothing in the drawing or the
        tracker. The drawing must have been saved once."""
        return run_link(tracker, sheet, groups, codes)

    @tool
    def vw_planning_unlink() -> dict[str, Any]:
        """Remove the tracker link of the open drawing file. Changes nothing else."""
        return run_unlink()

    @tool
    def vw_planning_write_back(
        updates: list[dict[str, Any]],
        tracker: str | None = None,
        sheet: str | None = None,
    ) -> dict[str, Any]:
        """Write the drawing columns back to the task tracker: updates is
        [{row, field: 'drawing_progress' | 'drawing_status', value, expect}], with `row` from
        vw_planning_status and `expect` the value it showed (refused when the cell has changed
        since). Values must be in the tracker's dropdown list. Only those cells change inside the
        .xlsx (logos, colours, comments and dropdowns stay), a backup copy is kept in
        ~/.vectorworks-mcp/planning/backups, and it is refused while the file is open in Excel.
        Only call this when the user asked to write to the tracker."""
        return run_write_back(updates, tracker, sheet)

    return tools
