"""Authorize temporary job files and saved work assets."""

import hashlib
import re
import secrets
from contextlib import closing
from pathlib import Path

from fastapi import HTTPException, Request, Response

from auth import _cookie_secure
from db import get_connection

_COOKIE = "smartmerch_assets"
_TOKEN = re.compile(r"[0-9a-f]{64}")
_JOB = re.compile(r"[0-9a-f]{12}")
_MARKER = ".owner"


def asset_session(request: Request, response: Response) -> str:
    token = request.cookies.get(_COOKIE, "")
    if not _TOKEN.fullmatch(token):
        token = secrets.token_hex(32)
        response.set_cookie(
            _COOKIE, token, httponly=True, secure=_cookie_secure(),
            samesite="lax", path="/",
        )
    return token


def create_job(directory: Path, request: Request, response: Response) -> None:
    token = asset_session(request, response)
    directory.mkdir(parents=True)
    (directory / _MARKER).write_text(_digest(token), encoding="ascii")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def require_job(directory: Path, request: Request) -> None:
    token = request.cookies.get(_COOKIE, "")
    if _TOKEN.fullmatch(token) and _JOB.fullmatch(directory.name):
        try:
            owner = (directory / _MARKER).read_text(encoding="ascii")
        except FileNotFoundError:
            pass
        else:
            if secrets.compare_digest(owner, _digest(token)):
                return
    raise HTTPException(404, "找不到该任务。")


def require_upload_job(root: Path, job_id: str, request: Request) -> None:
    if not _JOB.fullmatch(job_id):
        raise HTTPException(404, "找不到该任务。")
    require_job(root / job_id, request)


def generated_asset(root: Path, path: Path, request: Request) -> None:
    parts = path.relative_to(root.resolve()).parts
    if parts and parts[0] == "editor_assets":
        token = request.cookies.get(_COOKIE, "")
        if _TOKEN.fullmatch(token):
            return
        raise HTTPException(404, "找不到素材。")
    job_depth = 2 if parts[0] in {"analysis", "template_jobs"} else 1
    if len(parts) <= job_depth or any(part.startswith(".") for part in parts):
        raise HTTPException(404, "找不到素材。")
    require_job(root.joinpath(*parts[:job_depth]), request)


def require_work_owner(work_id: str, user_id: str) -> None:
    with closing(get_connection()) as connection:
        work = connection.execute(
            "SELECT 1 FROM works WHERE id = ? AND user_id = ?", (work_id, user_id)
        ).fetchone()
    if work is None:
        raise HTTPException(404, "找不到作品。")

