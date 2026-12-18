"""Progress tracking for long-running generation requests."""

from __future__ import annotations

import copy
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_PERSIST_PATHS: dict[str, Path] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _persist_locked(job_id: str, job: dict[str, Any]) -> None:
    path = _PERSIST_PATHS.get(job_id)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
        temporary.write_text(
            json.dumps(job, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    except OSError:
        # Progress persistence must never break the generation itself.
        pass


def create(job_id: str, *, persist_path: Path | None = None) -> dict[str, Any]:
    with _LOCK:
        if persist_path is not None:
            _PERSIST_PATHS[job_id] = Path(persist_path)
        job = {
            "jobId": job_id,
            "status": "queued",
            "events": [],
            "current": "任务已创建",
            "result": None,
            "error": "",
            "updatedAt": _now(),
        }
        _JOBS[job_id] = job
        _persist_locked(job_id, job)
        return copy.deepcopy(job)


def event(
    job_id: str,
    message: str,
    *,
    key: str = "",
    status: str = "running",
) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        events = job["events"]
        existing = next(
            (item for item in events if key and item.get("key") == key),
            None,
        )
        payload = {
            "key": key or f"event-{len(events) + 1}",
            "message": message,
            "status": status,
            "updatedAt": _now(),
        }
        if existing is not None:
            existing.update(payload)
        else:
            events.append(payload)
        job["status"] = "running"
        job["current"] = message
        job["updatedAt"] = payload["updatedAt"]
        _persist_locked(job_id, job)


def complete(job_id: str, result: dict[str, Any]) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job["status"] = "completed"
        job["current"] = "生成完成"
        job["result"] = copy.deepcopy(result)
        job["updatedAt"] = _now()
        _persist_locked(job_id, job)


def fail(job_id: str, error: str) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job["status"] = "failed"
        job["current"] = error
        job["error"] = error
        job["updatedAt"] = _now()
        _persist_locked(job_id, job)


def get(job_id: str, *, persist_path: Path | None = None) -> dict[str, Any] | None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            path = Path(persist_path) if persist_path is not None else _PERSIST_PATHS.get(job_id)
            if path is not None and path.is_file():
                try:
                    loaded = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    loaded = None
                if isinstance(loaded, dict):
                    job = loaded
                    _JOBS[job_id] = job
                    _PERSIST_PATHS.setdefault(job_id, path)
        return copy.deepcopy(job) if job is not None else None
