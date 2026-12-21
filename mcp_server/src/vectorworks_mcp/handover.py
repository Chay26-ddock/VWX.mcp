"""Background Job Manager with Server-Sent Events (SSE) progress & cancellation,
plus the One-Click Studio Handover / Issue Pipeline.
"""
from __future__ import annotations

import json
import queue
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class BackgroundJob:
    job_id: str
    kind: str
    title: str
    status: str = "running"  # running | done | cancelled | error
    progress: int = 0
    total: int = 100
    message: str = "Starting…"
    steps: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    created_at: float = field(default_factory=time.time)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    _listeners: list[queue.Queue[dict[str, Any] | None]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "title": self.title,
            "status": self.status,
            "progress": self.progress,
            "total": self.total,
            "pct": int(round(100.0 * self.progress / max(1, self.total))),
            "message": self.message,
            "steps": list(self.steps),
            "result": self.result,
            "error": self.error,
        }

    def emit(self, event_type: str = "progress") -> None:
        payload = {"type": event_type, **self.snapshot()}
        with self._lock:
            for q in list(self._listeners):
                try:
                    q.put_nowait(payload)
                except Exception:
                    pass

    def subscribe(self) -> queue.Queue[dict[str, Any] | None]:
        q: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=256)
        with self._lock:
            q.put_nowait({"type": "snapshot", **self.snapshot()})
            if self.status in ("done", "cancelled", "error"):
                q.put_nowait(None)
            else:
                self._listeners.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any] | None]) -> None:
        with self._lock:
            if q in self._listeners:
                self._listeners.remove(q)

    def finish(self, status: str, message: str, result: dict[str, Any] | None = None, error: str = "") -> None:
        self.status = status
        self.message = message
        if result is not None:
            self.result = result
        if error:
            self.error = error
        if status == "done":
            self.progress = self.total
        payload = {"type": status, **self.snapshot()}
        with self._lock:
            for q in list(self._listeners):
                try:
                    q.put_nowait(payload)
                    q.put_nowait(None)
                except Exception:
                    pass
            self._listeners.clear()


_JOBS: dict[str, BackgroundJob] = {}
_JOBS_LOCK = threading.Lock()


def _prune_old_jobs() -> None:
    now = time.time()
    with _JOBS_LOCK:
        stale = [jid for jid, j in _JOBS.items() if (now - j.created_at) > 3600 and j.status != "running"]
        for jid in stale:
            _JOBS.pop(jid, None)


def start_job(kind: str, title: str, worker_fn: Callable[[BackgroundJob], None]) -> BackgroundJob:
    _prune_old_jobs()
    jid = secrets.token_hex(8)
    job = BackgroundJob(job_id=jid, kind=kind, title=title)
    with _JOBS_LOCK:
        _JOBS[jid] = job

    def _runner() -> None:
        try:
            worker_fn(job)
        except Exception as exc:
            if job.status == "running":
                job.finish("error", f"Failed: {exc}", error=str(exc))

    t = threading.Thread(target=_runner, name=f"vw-job-{jid}", daemon=True)
    t.start()
    return job


def get_job(job_id: str) -> BackgroundJob | None:
    with _JOBS_LOCK:
        return _JOBS.get(job_id)


def cancel_job(job_id: str) -> BackgroundJob | None:
    job = get_job(job_id)
    if job and job.status == "running":
        job.cancel_event.set()
        job.message = "Cancelling after current step…"
        job.emit("cancelling")
    return job


def sanitize_slug(name: str, fallback: str = "Vectorworks") -> str:
    stem = Path(name or fallback).stem if "." in (name or "") else (name or fallback)
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return cleaned[:48] or fallback


def build_issue_folder(base_dir: str, doc_name: str, issue_label: str = "") -> Path:
    root = Path(base_dir or "~/Desktop/VW_Exports").expanduser().resolve()
    date_str = time.strftime("%Y-%m-%d")
    slug = sanitize_slug(doc_name, "Project")
    suffix = ("_" + sanitize_slug(issue_label, "")) if issue_label.strip() else ""
    folder = root / f"{date_str}_{slug}{suffix}_Issue"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def write_issue_manifest(folder: Path, manifest: dict[str, Any]) -> Path:
    mpath = folder / "ISSUE_MANIFEST.json"
    mpath.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return mpath
