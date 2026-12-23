"""Progress tracking for long-running generation requests."""

from __future__ import annotations

import copy
import json
import os
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_PERSIST_PATHS: dict[str, Path] = {}


_FINISHED: OrderedDict[str, float] = OrderedDict()
_CACHE_LIMIT = 64
_CACHE_SECONDS = 600
_HEARTBEAT_SECONDS = 15
_STALE_SECONDS = 90
_heartbeat: threading.Thread | None = None


def _prune_locked() -> None:
    cutoff = time.monotonic() - _CACHE_SECONDS
    while _FINISHED:
        oldest = next(iter(_FINISHED.values()))
        if len(_FINISHED) <= _CACHE_LIMIT and oldest > cutoff:
            break
        key, _ = _FINISHED.popitem(last=False)
        _JOBS.pop(key, None)
        _PERSIST_PATHS.pop(key, None)


def _heartbeat_loop() -> None:
    # Only this process's own active jobs are in memory. Readers never renew leases.
    while True:
        time.sleep(_HEARTBEAT_SECONDS)
        with _LOCK:
            _prune_locked()
            for key, path in _PERSIST_PATHS.items():
                if key in _JOBS and key not in _FINISHED:
                    try:
                        os.utime(path, None)
                    except OSError:
                        pass


def _finish_locked(job_id: str, job: dict[str, Any]) -> None:
    _persist_locked(job_id, job)
    _FINISHED[job_id] = time.monotonic()
    _FINISHED.move_to_end(job_id)
    _prune_locked()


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
    global _heartbeat
    with _LOCK:
        _FINISHED.pop(job_id, None)
        if persist_path is not None:
            if _heartbeat is None or not _heartbeat.is_alive():
                _heartbeat = threading.Thread(target=_heartbeat_loop, daemon=True)
                _heartbeat.start()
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
        if job is None or job_id in _FINISHED:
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
        if job is None or job_id in _FINISHED:
            return
        job["status"] = "completed"
        job["current"] = "生成完成"
        job["result"] = copy.deepcopy(result)
        job["updatedAt"] = _now()
        _finish_locked(job_id, job)


def fail(job_id: str, error: str) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None or job_id in _FINISHED:
            return
        job["status"] = "failed"
        job["current"] = error
        job["error"] = error
        job["updatedAt"] = _now()
        _finish_locked(job_id, job)


def get(job_id: str, *, persist_path: Path | None = None) -> dict[str, Any] | None:
    with _LOCK:
        _prune_locked()
        job = _JOBS.get(job_id)
        if job is not None:
            return copy.deepcopy(job)
        path = Path(persist_path) if persist_path is not None else _PERSIST_PATHS.get(job_id)
    if path is None:
        return None
    # A different worker owns this job. Read a fresh atomic snapshot on each poll.
    try:
        with path.open(encoding="utf-8") as stream:
            loaded = json.load(stream)
            modified = os.fstat(stream.fileno()).st_mtime
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(loaded, dict):
        return None
    if loaded.get("status") in ("queued", "running") and time.time() - modified > _STALE_SECONDS:
        # Never overwrite a potentially live worker's snapshot.
        loaded.update(status="failed", error="生成任务已中断，请重新生成。")
    return loaded
