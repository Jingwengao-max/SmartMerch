"""In-memory progress tracking for long-running generation requests."""

from __future__ import annotations

import copy
import threading
from datetime import datetime, timezone
from typing import Any


_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}


def create(job_id: str) -> dict[str, Any]:
    with _LOCK:
        job = {
            "jobId": job_id,
            "status": "queued",
            "events": [],
            "current": "任务已创建",
            "result": None,
            "error": "",
            "updatedAt": datetime.now(timezone.utc).isoformat(),
        }
        _JOBS[job_id] = job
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
            "updatedAt": datetime.now(timezone.utc).isoformat(),
        }
        if existing is not None:
            existing.update(payload)
        else:
            events.append(payload)
        job["status"] = "running"
        job["current"] = message
        job["updatedAt"] = payload["updatedAt"]


def complete(job_id: str, result: dict[str, Any]) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job["status"] = "completed"
        job["current"] = "生成完成"
        job["result"] = copy.deepcopy(result)
        job["updatedAt"] = datetime.now(timezone.utc).isoformat()


def fail(job_id: str, error: str) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job["status"] = "failed"
        job["current"] = error
        job["error"] = error
        job["updatedAt"] = datetime.now(timezone.utc).isoformat()


def get(job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _JOBS.get(job_id)
        return copy.deepcopy(job) if job is not None else None
