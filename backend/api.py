"""商品图到可编辑海报的完整Web API。"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image

from background_texture import build_textured_background
from decoration_catalog import (
    LIBRARY_DIR as DECORATION_LIBRARY_DIR,
)
from decoration_service import fill_required_decoration_slots
from decoration_prompt import compose_decoration_prompts
from layout_engine import extract_product_features
from main import preload_product_model
from services.product_image import prepare_product
from poster_design_adapter import normalize_template
from poster_design_source import (
    STATIC_DIR as POSTER_DESIGN_STATIC_DIR,
    list_templates as list_poster_design_templates,
    load_template as load_poster_design_template,
)
from poster_analyzer import analyze_reference
from quality_evaluator import evaluate_document
from cloud_persistence import save_feedback
from generation_jobs import (
    complete as complete_generation_job,
    create as create_generation_job,
    event as generation_job_event,
    fail as fail_generation_job,
    get as get_generation_job,
)
from template_compiler import GENERATED_IMAGE_ROLES, compile_analysis
from template_copywriter import generate_template_copy, refine_template_copy
from template_instantiate import extract_product_color, instantiate_template
from template_store import (
    delete_template as delete_dynamic_template,
    list_templates as list_dynamic_templates,
    load_template as load_dynamic_template,
    save_template as save_dynamic_template,
)

from auth import get_current_user, router as auth_router
from db import init_db, WORKS_DIR
from works import router as works_router
from routers.cutout import create_cutout_router
from routers.copywriting import _job_product_path, create_copywriting_router
from routers.system import create_system_router
from routers.generation import create_generation_router
from services.rendering import PosterRenderer
from services.asset_access import (
    asset_session,
    create_job,
    generated_asset,
    require_job,
    require_upload_job,
    require_work_owner,
)
from services.template_preview import render_template_preview
from services.account_bootstrap import (
    KEY_ENV as ACCOUNT_BUNDLE_KEY_ENV,
    bootstrap_account_bundle,
)
from services.job_concurrency import (
    background_generation_slot,
    generation_admission,
    limit_image_jobs,
)


def _load_local_env() -> None:
    """手动运行 api.py 时也读取本地 .env；不覆盖已有的环境变量。"""
    project_root = Path(__file__).resolve().parent.parent
    for candidate in (project_root / ".env", Path(__file__).resolve().parent / ".env"):
        if not candidate.is_file():
            continue
        try:
            lines = candidate.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key:
                os.environ.setdefault(key, value.strip().strip('"').strip("'"))


_load_local_env()

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
FRONTEND_DIR = ROOT.parent / "dist"
BUILTIN_TEMPLATE_DIR = ROOT / "builtin_templates"
RUNTIME_DIR = Path(os.getenv("SMARTMERCH_RUNTIME_DIR", str(ROOT))).expanduser().resolve()
GENERATED_DIR = RUNTIME_DIR / "generated"
DATA_DIR = RUNTIME_DIR / "data"
DYNAMIC_TEMPLATE_DIR = GENERATED_DIR / "templates"
GENERATED_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)
DYNAMIC_TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
WORKS_DIR.mkdir(parents=True, exist_ok=True)

_poster_renderer = PosterRenderer(
    generated_dir=GENERATED_DIR,
    works_dir=WORKS_DIR,
    decoration_dir=DECORATION_LIBRARY_DIR,
    poster_design_dir=POSTER_DESIGN_STATIC_DIR,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("PRODUCT_CUTOUT_PRELOAD") == "1":
        threading.Thread(target=preload_product_model, name="cutout-preload", daemon=True).start()
    yield


app = FastAPI(title="AI商品海报工作室", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
if DECORATION_LIBRARY_DIR.is_dir():
    app.mount(
        "/decorations",
        StaticFiles(directory=DECORATION_LIBRARY_DIR),
        name="decorations",
    )
if WEB_DIR.is_dir():
    app.mount("/web", StaticFiles(directory=WEB_DIR), name="web")
if POSTER_DESIGN_STATIC_DIR.is_dir():
    app.mount(
        "/poster-design-static",
        StaticFiles(directory=POSTER_DESIGN_STATIC_DIR),
        name="poster-design-static",
    )

# 认证接口必须在 SPA 兜底路由之前注册，避免 /api/auth/* 被兜底返回 HTML。
@app.post("/api/asset-session", status_code=204, dependencies=[Depends(asset_session)])
def initialize_asset_session():
    pass


@app.api_route("/generated/{asset_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def read_generated_asset(asset_path: str, request: Request):
    path = _checked_asset_path(f"/generated/{asset_path}", request)
    if not path.is_file():
        raise HTTPException(404, "找不到素材。")
    return FileResponse(path, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@app.api_route("/works-static/{asset_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def read_work_asset(asset_path: str, request: Request):
    path = _checked_asset_path(f"/works-static/{asset_path}", request)
    if not path.is_file():
        raise HTTPException(404, "找不到素材。")
    return FileResponse(path, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


def _checked_asset_path(url: str, request: Request) -> Path:
    try:
        path = _asset_path(url)
    except ValueError as error:
        raise HTTPException(404, "找不到素材。") from error
    if url.startswith("/generated/"):
        generated_asset(GENERATED_DIR, path, request)
    elif url.startswith("/works-static/"):
        relative = path.relative_to(WORKS_DIR.resolve())
        if len(relative.parts) != 3 or any(part.startswith(".") for part in relative.parts):
            raise HTTPException(404, "找不到素材。")
        require_work_owner(relative.parts[0], get_current_user(request)["id"])
    return path

app.include_router(auth_router)
app.include_router(works_router)
init_db()
_account_bootstrap = bootstrap_account_bundle()
if _account_bootstrap["status"] in {"imported", "already_imported"}:
    print(
        "账号迁移包状态："
        f"{_account_bootstrap['status']}，作品数：{_account_bootstrap.get('works', 0)}",
        flush=True,
    )
elif (
    _account_bootstrap.get("reason") == "key_missing"
    and os.getenv("SMARTMERCH_RUNTIME_DIR")
):
    print(
        "账号迁移包已随代码部署，但尚未配置 "
        f"{ACCOUNT_BUNDLE_KEY_ENV}，本次未自动导入。",
        flush=True,
    )


def _public(path: Path) -> str:
    return f"/generated/{path.relative_to(GENERATED_DIR).as_posix()}"


def _refresh_template_preview(template: dict[str, Any]) -> Path:
    template_id = str(template.get("templateId") or "")
    if not template_id:
        raise ValueError("模板缺少 templateId，无法生成预览图。")
    directory = DYNAMIC_TEMPLATE_DIR / template_id
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "preview.jpg"
    temporary = directory / f".preview-{uuid.uuid4().hex}.jpg"
    try:
        render_template_preview(template, _poster_renderer).save(
            temporary,
            format="JPEG",
            quality=88,
            optimize=True,
        )
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def _builtin_template_ids() -> list[str]:
    index_path = BUILTIN_TEMPLATE_DIR / "index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    ids = index.get("templateIds") if isinstance(index, dict) else None
    if not isinstance(ids, list):
        return []
    result = []
    for value in ids:
        template_id = str(value or "").strip()
        if (
            template_id
            and template_id not in result
            and (BUILTIN_TEMPLATE_DIR / template_id / "template.json").is_file()
        ):
            result.append(template_id)
    return result


def _is_builtin_template(template_id: str) -> bool:
    return template_id in _builtin_template_ids()


def _load_any_template(template_id: str) -> dict[str, Any]:
    builtin = _is_builtin_template(template_id)
    directory = BUILTIN_TEMPLATE_DIR if builtin else DYNAMIC_TEMPLATE_DIR
    template = load_dynamic_template(template_id, directory)
    template["builtin"] = builtin
    return template


def _ensure_template_preview(summary: dict[str, Any]) -> dict[str, Any]:
    template_id = str(summary.get("templateId") or "")
    if not template_id:
        return summary
    directory = DYNAMIC_TEMPLATE_DIR / template_id
    preview_path = directory / "preview.jpg"
    source_path = directory / "template.json"
    try:
        stale = not preview_path.is_file() or (
            source_path.is_file()
            and preview_path.stat().st_mtime_ns < source_path.stat().st_mtime_ns
        )
        if stale:
            template = load_dynamic_template(template_id, DYNAMIC_TEMPLATE_DIR)
            _refresh_template_preview(template)
        if preview_path.is_file():
            version = preview_path.stat().st_mtime_ns
            summary["previewUrl"] = (
                f"/api/templates/{template_id}/preview?v={version}"
            )
    except Exception as error:
        print(f"模板预览图生成失败（{template_id}）：{error}", flush=True)
    summary["builtin"] = False
    return summary


@app.post("/api/editor-assets", dependencies=[Depends(limit_image_jobs)])
async def upload_editor_asset(
    request: Request,
    response: Response,
    image: UploadFile = File(...),
):
    """Store a user-supplied image for editable image layers."""
    asset_session(request, response)
    suffix = Path(image.filename or "asset.png").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(400, "请上传 PNG、JPG 或 WEBP 图片。")
    target_dir = GENERATED_DIR / "editor_assets"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{uuid.uuid4().hex}{suffix}"
    target.write_bytes(image.file.read())
    try:
        with Image.open(target) as opened:
            dimensions = [opened.width, opened.height]
            opened.verify()
    except Exception as error:
        target.unlink(missing_ok=True)
        raise HTTPException(400, "上传的图片无法读取。") from error
    return {
        "url": _public(target),
        "width": dimensions[0],
        "height": dimensions[1],
    }


@app.post("/api/editor/background-texture", dependencies=[Depends(limit_image_jobs)])
def render_editor_background(
    payload: dict[str, Any],
    request: Request,
    response: Response,
):
    """Regenerate only the editable poster background texture."""
    asset_session(request, response)
    try:
        width = int(payload.get("width", 0))
        height = int(payload.get("height", 0))
        color = str(payload.get("color", "")).strip()
        texture = str(payload.get("texture", "none")).strip().lower()
        intensity = float(payload.get("intensity", 0.12))
        scale = float(payload.get("scale", 1.0))
        token = str(payload.get("token", "editor"))
    except (TypeError, ValueError) as error:
        raise HTTPException(400, "背景纹理参数无效。") from error
    if not 1 <= width <= 4096 or not 1 <= height <= 4096:
        raise HTTPException(400, "背景尺寸必须在 1 到 4096 像素之间。")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise HTTPException(400, "背景颜色必须是 #rrggbb。")
    if texture not in {"none", "paper", "linen", "concrete", "canvas", "grain"}:
        raise HTTPException(400, "背景纹理类型无效。")

    target_dir = GENERATED_DIR / "editor_assets"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"background_{uuid.uuid4().hex}.jpg"
    image = build_textured_background(
        (width, height),
        color,
        texture=texture,
        intensity=intensity,
        scale=scale,
        token=token,
    )
    image.save(target, quality=94, optimize=True)
    return {"url": _public(target)}


app.include_router(create_cutout_router(GENERATED_DIR, _public))
app.include_router(create_copywriting_router(GENERATED_DIR))
app.include_router(create_system_router(RUNTIME_DIR))
app.include_router(
    create_generation_router(GENERATED_DIR, _public, _poster_renderer.render)
)


def _slot_position(bbox: list[float]) -> str:
    center_x = float(bbox[0]) + float(bbox[2]) / 2
    center_y = float(bbox[1]) + float(bbox[3]) / 2
    horizontal = "左" if center_x < 0.34 else "右" if center_x > 0.66 else "中"
    vertical = "上" if center_y < 0.34 else "下" if center_y > 0.66 else "中"
    if horizontal == "中" and vertical == "中":
        return "画面中央"
    return f"{vertical}{horizontal}"


def _visible_alpha_ratio(image: Image.Image) -> float:
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    visible = sum(1 for value in alpha.get_flattened_data() if value > 16)
    return visible / max(1, rgba.width * rgba.height)


def _append_decoration_generation_plan(
    log_path: Path,
    slots: list[dict[str, Any]],
    slot_prompts: dict[str, str],
    poster_prompt: str,
    generation_results: dict[str, Any] | None = None,
) -> None:
    if not log_path.is_file():
        return
    try:
        payload = json.loads(log_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    payload["generation"] = {
        "posterPrompt": poster_prompt,
        "slotPrompts": slot_prompts,
        "slots": slots,
        "results": generation_results or {},
    }
    log_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _asset_path(url: str, *, works_root: Path | None = None) -> Path:
    return _poster_renderer.asset_path(url, works_root=works_root)







def _render(document: dict[str, Any], *, works_root: Path | None = None) -> Image.Image:
    return _poster_renderer.render(
        document,
        works_root=works_root,
        asset_resolver=_asset_path,
    )





@app.get("/")
def index():
    # Serve the Vue entry point first so the router can render HomePage at /.
    for directory in (FRONTEND_DIR, WEB_DIR):
        index_file = directory / "index.html"
        if index_file.is_file():
            return FileResponse(index_file)
    return {
        "name": "SmartMerch Poster API",
        "status": "ok",
        "docs": "/docs",
        "health": "/api/health",
    }


@app.get("/api/poster-design/templates")
def poster_design_templates():
    try:
        return {
            "source": "poster-design/service/seed/poster.db",
            "templates": list_poster_design_templates(0),
            "components": list_poster_design_templates(1),
        }
    except Exception as error:
        raise HTTPException(503, f"读取 poster-design 模板库失败：{error}") from error


@app.get("/api/poster-design/templates/{template_id}")
def poster_design_template(template_id: int):
    try:
        document = normalize_template(load_poster_design_template(template_id))
        document["source"] = "poster-design"
        return document
    except KeyError as error:
        raise HTTPException(404, str(error)) from error
    except Exception as error:
        raise HTTPException(500, f"转换 poster-design 模板失败：{error}") from error




@app.post("/api/evaluate")
def evaluate(document: dict[str, Any]):
    return evaluate_document(document)


@app.post("/api/import-template")
def import_template(payload: dict[str, Any]):
    try:
        return normalize_template(payload)
    except Exception as error:
        raise HTTPException(400, f"模板转换失败：{error}") from error


@app.post("/api/templates/compile")
def compile_poster_template(payload: dict[str, Any]):
    analysis = payload.get("analysis", payload)
    if not isinstance(analysis, dict):
        raise HTTPException(400, "analysis 必须是 JSON 对象。")
    try:
        return compile_analysis(
            analysis,
            template_id=str(payload.get("templateId", "template_001")),
            name=str(payload.get("name", "未命名模板")),
        )
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.post("/api/templates", dependencies=[Depends(get_current_user)])
def save_poster_template(payload: dict[str, Any]):
    template = payload.get("template", payload)
    if not isinstance(template, dict):
        raise HTTPException(400, "template 必须是 JSON 对象。")
    requested_id = str(
        payload.get("templateId") or template.get("templateId") or ""
    ).strip()
    if _is_builtin_template(requested_id):
        raise HTTPException(403, "系统内置模板只读，不能覆盖。")
    try:
        saved = save_dynamic_template(
            template,
            DYNAMIC_TEMPLATE_DIR,
            template_id=requested_id,
        )
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    try:
        _refresh_template_preview(saved)
    except Exception as error:
        print(f"模板预览图生成失败（{saved.get('templateId', '')}）：{error}", flush=True)
    return saved


@app.get("/api/templates")
def dynamic_templates():
    builtin_summaries = {
        summary["templateId"]: summary
        for summary in list_dynamic_templates(BUILTIN_TEMPLATE_DIR)
    }
    templates = []
    builtin_ids = _builtin_template_ids()
    for template_id in builtin_ids:
        summary = builtin_summaries.get(template_id)
        if summary is None:
            continue
        summary["builtin"] = True
        preview_path = BUILTIN_TEMPLATE_DIR / template_id / "preview.jpg"
        if preview_path.is_file():
            summary["previewUrl"] = (
                f"/api/templates/{template_id}/preview?v={preview_path.stat().st_mtime_ns}"
            )
        templates.append(summary)
    reserved_ids = set(builtin_ids)
    templates.extend(
        _ensure_template_preview(summary)
        for summary in list_dynamic_templates(DYNAMIC_TEMPLATE_DIR)
        if summary.get("templateId") not in reserved_ids
    )
    return {
        "templates": templates
    }


@app.get("/api/templates/{template_id}/preview", include_in_schema=False)
def dynamic_template_preview(template_id: str):
    builtin = _is_builtin_template(template_id)
    directory = BUILTIN_TEMPLATE_DIR if builtin else DYNAMIC_TEMPLATE_DIR
    try:
        template = load_dynamic_template(template_id, directory)
        preview_path = directory / template_id / "preview.jpg"
        source_path = directory / template_id / "template.json"
        stale = not preview_path.is_file() or (
            source_path.is_file()
            and preview_path.stat().st_mtime_ns < source_path.stat().st_mtime_ns
        )
        if stale and not builtin:
            preview_path = _refresh_template_preview(template)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    if not preview_path.is_file():
        raise HTTPException(404, "模板预览图不可用。")
    return FileResponse(
        preview_path,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.get("/api/templates/{template_id}")
def dynamic_template(template_id: str):
    try:
        return _load_any_template(template_id)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.put("/api/templates/{template_id}", dependencies=[Depends(get_current_user)])
def update_poster_template(template_id: str, payload: dict[str, Any]):
    """Update an existing template: prompt, layers, bbox, zIndex, fields…"""
    if _is_builtin_template(template_id):
        raise HTTPException(403, "系统内置模板只读，不能编辑或重命名。")
    template = payload.get("template", payload)
    if not isinstance(template, dict):
        raise HTTPException(400, "template 必须是 JSON 对象。")
    try:
        existing = load_dynamic_template(template_id, DYNAMIC_TEMPLATE_DIR)
        merged = {**existing, **template, "templateId": template_id}
        saved = save_dynamic_template(
            merged, DYNAMIC_TEMPLATE_DIR, template_id=template_id
        )
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    try:
        _refresh_template_preview(saved)
    except Exception as error:
        print(f"模板预览图生成失败（{template_id}）：{error}", flush=True)
    return saved


@app.delete("/api/templates/{template_id}", dependencies=[Depends(get_current_user)])
def delete_poster_template(template_id: str):
    if _is_builtin_template(template_id):
        raise HTTPException(403, "系统内置模板只读，不能删除。")
    try:
        removed = delete_dynamic_template(template_id, DYNAMIC_TEMPLATE_DIR)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except OSError as error:
        raise HTTPException(500, f"删除模板失败：{error}") from error
    return {"ok": True, "templateId": removed}


@app.get("/api/generation-jobs/{job_id}")
def generation_job_status(job_id: str, request: Request):
    job_dir = GENERATED_DIR / "template_jobs" / job_id
    require_job(job_dir, request)
    job = get_generation_job(
        job_id,
        persist_path=job_dir / "generation_job.json",
    )
    if job is None:
        raise HTTPException(404, "找不到生成任务。")
    return job


def _run_async_dynamic_generation(*args: Any) -> None:
    job_id = str(args[0]) if args else ""
    try:
        _run_admitted_generation(*args)
    except Exception as error:
        fail_generation_job(job_id, f"模板生成失败：{error}")
    finally:
        generation_admission.release()


def _run_admitted_generation(*args: Any) -> None:
    job_id = str(args[0])
    slots = background_generation_slot()
    waited = False
    if not slots.acquire(blocking=False):
        waited = True
        generation_job_event(
            job_id,
            "正在排队等待生成资源",
            key="queue",
            status="running",
        )
        slots.acquire()
    try:
        if waited:
            generation_job_event(
                job_id,
                "已获得生成资源，开始生成",
                key="queue",
                status="done",
            )
        _run_async_dynamic_generation_inner(*args)
    finally:
        slots.release()


def _run_async_dynamic_generation_inner(
    job_id: str,
    template_id: str,
    template: dict[str, Any],
    content: dict[str, Any],
    source: Path,
    job_dir: Path,
    upload_job_id: str,
) -> None:
    try:
        generation_job_event(
            job_id,
            "正在抠取商品",
            key="product-cutout",
            status="running",
        )
        product_path = job_dir / "product_cutout.png"
        product = prepare_product(
            source,
            product_path,
            GENERATED_DIR,
            upload_job_id,
        )
        product_visible_ratio = _visible_alpha_ratio(product)
        product_features = extract_product_features(product)
        product_color = extract_product_color(product)
        generation_job_event(
            job_id,
            "已完成商品抠图",
            key="product-cutout",
            status="done",
        )

        width = int(template["canvas"]["width"])
        height = int(template["canvas"]["height"])
        background_config = template.get("background") or {}
        palette = (template.get("style") or {}).get("palette") or []
        background_color = str(
            background_config.get("color") or (palette[0] if palette else "#f5f5f5")
        )
        background_path = job_dir / "background_solid.jpg"
        build_textured_background(
            (width, height),
            background_color,
            texture=background_config.get("texture", "none"),
            intensity=background_config.get("textureIntensity", 0.12),
            scale=background_config.get("textureScale", 1.0),
            token=job_id,
        ).save(background_path, quality=94)

        generation_job_event(
            job_id,
            "正在应用模板排版",
            key="template-layout",
            status="running",
        )
        document = instantiate_template(
            template,
            content,
            product_url=_public(product_path),
            background_url=_public(background_path),
            product_size=product.size,
            product_visible_ratio=product_visible_ratio,
            product_color=product_color,
            document_id=f"template_{job_id}",
        )
        generation_job_event(
            job_id,
            "已完成模板文字与商品排版",
            key="template-layout",
            status="done",
        )

        decoration_slots = []
        for layer_index, layer in enumerate(template.get("layers", []), start=1):
            if (
                layer.get("type") != "image"
                or layer.get("role") not in GENERATED_IMAGE_ROLES
                or layer.get("assetId")
                or layer.get("src")
            ):
                continue
            bbox = layer.get("bbox") or []
            if not isinstance(bbox, list) or len(bbox) != 4:
                continue
            decoration_slots.append({
                "slotId": str(layer.get("id") or f"decoration_{layer_index}"),
                "role": str(layer.get("role", "decoration")),
                "x": round(float(bbox[0]) * width),
                "y": round(float(bbox[1]) * height),
                "width": max(1, round(float(bbox[2]) * width)),
                "height": max(1, round(float(bbox[3]) * height)),
                "bboxAspect": round(
                    float(bbox[2]) / max(0.000001, float(bbox[3])),
                    6,
                ),
                "position": _slot_position(bbox),
                "importance": str(layer.get("importance", "secondary")),
                "description": str(layer.get("description", "")),
                "rotation": float(layer.get("rotation", 0)),
                "zIndex": int(layer.get("zIndex", 2)),
                "opacity": float(layer.get("opacity", 0.9)),
            })

        template_decorations = {
            str(item.get("id")): item
            for item in (template.get("decorations") or [])
            if isinstance(item, dict) and item.get("id")
        }
        for slot in decoration_slots:
            metadata = template_decorations.get(slot["slotId"], {})
            is_geometric = slot.get("role") == "geometricPattern"
            slot["function"] = str(metadata.get(
                "function",
                "版式几何装饰" if is_geometric else "装饰",
            ))
            slot["kind"] = str(metadata.get(
                "kind",
                "几何图案" if is_geometric else "图形",
            ))

        product_title = ""
        for title_key in ("title", "productName", "subtitle", "name"):
            candidate = content.get(title_key)
            if isinstance(candidate, str) and candidate.strip():
                product_title = candidate.strip()
                break
        if not product_title:
            product_title = next(
                (
                    str(value).strip()
                    for value in content.values()
                    if isinstance(value, str) and str(value).strip()
                ),
                "",
            )
        product_context = {
            "name": product_title or "未提供",
            "shape": str(product_features.get("shape", "未知")),
            "mainColorRgb": list(product_features.get("mean_rgb", [])),
        }

        decoration_generation_log: dict[str, Any] = {}
        if decoration_slots:
            generation_job_event(
                job_id,
                "正在规划装饰题材",
                key="decoration-plan",
                status="running",
            )
            decoration_plan_path = job_dir / "decoration_plan.json"
            decoration_intents = [
                {
                    "id": slot["slotId"],
                    "function": slot.get("function", "装饰"),
                    "kind": slot.get("kind", "图形"),
                    "importance": slot.get("importance", "secondary"),
                    "description": slot.get("description", ""),
                    "bbox": [
                        slot.get("x", 0),
                        slot.get("y", 0),
                        slot.get("width", 0),
                        slot.get("height", 0),
                    ],
                }
                for slot in decoration_slots
            ]
            decoration_plan = compose_decoration_prompts(
                style=[
                    str(item)
                    for item in ((template.get("style") or {}).get("adjectives") or [])
                ],
                decorations=decoration_intents,
                product_title=product_title,
                log_path=decoration_plan_path,
                metadata={"jobId": job_id, "templateId": template_id},
                product_context=product_context,
            )
            slot_prompts = {
                item["id"]: item["item"]
                for item in decoration_plan.get("decorations", [])
            }
            visual_styles = {
                item["id"]: item["style"]
                for item in decoration_plan.get("decorations", [])
            }
            for slot in decoration_slots:
                slot["visualStyle"] = visual_styles.get(slot["slotId"], "")
                slot["product"] = dict(product_context)
            generation_job_event(
                job_id,
                "已完成装饰规划",
                key="decoration-plan",
                status="done",
            )
            decoration_style = "、".join([
                *[
                    str(value).strip()
                    for value in (
                        (template.get("style") or {}).get("adjectives") or []
                    )
                    if str(value).strip()
                ],
                str((template.get("style") or {}).get("category", "")).strip(),
                str((template.get("style") or {}).get("tone", "")).strip(),
            ])
            decoration_query = (
                f"装饰视觉风格：{decoration_style or '与模板一致'}。"
                f"当前商品：{product_title or '未提供商品名'}；"
                f"商品轮廓：{product_features.get('shape', '未知')}，"
                f"商品主色RGB={product_features.get('mean_rgb', [])}。"
            )
            fill_required_decoration_slots(
                document,
                decoration_slots,
                poster_prompt=decoration_query,
                slot_prompts=slot_prompts,
                palette=palette,
                output_dir=job_dir / "decorations",
                public_prefix=_public(job_dir / "decorations"),
                generation_log=decoration_generation_log,
                on_progress=lambda item: generation_job_event(
                    job_id,
                    str(item.get("message", "")),
                    key=f"decoration-{item.get('slotId', '')}",
                    status=str(item.get("status", "running")),
                ),
            )
            _append_decoration_generation_plan(
                decoration_plan_path,
                decoration_slots,
                slot_prompts,
                decoration_query,
                decoration_generation_log,
            )

        generation_job_event(
            job_id,
            "正在合成最终画面",
            key="final-render",
            status="running",
        )
        preview_path = job_dir / "preview.jpg"
        _render(document).save(preview_path, quality=94)
        generation_job_event(
            job_id,
            "已完成最终画面",
            key="final-render",
            status="done",
        )
        complete_generation_job(job_id, {
            "jobId": job_id,
            "document": document,
            "previewUrl": _public(preview_path),
        })
    except Exception as error:
        fail_generation_job(job_id, f"模板生成失败：{error}")


@app.post(
    "/api/templates/{template_id}/generate-async",
    dependencies=[Depends(limit_image_jobs)],
)
def generate_from_dynamic_template_async(
    request: Request,
    response: Response,
    template_id: str,
    image: UploadFile = File(...),
    content_json: str = Form("{}", alias="content"),
    upload_job_id: str = Form("", alias="uploadJobId"),
):
    suffix = Path(image.filename or "product.png").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(400, "请上传 PNG、JPG 或 WEBP 商品图片。")
    try:
        template = _load_any_template(template_id)
        content = json.loads(content_json)
        if not isinstance(content, dict):
            raise ValueError("content 必须是 JSON 对象。")
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(400, str(error)) from error
    if upload_job_id:
        require_upload_job(GENERATED_DIR, upload_job_id, request)
    job_id = uuid.uuid4().hex[:12]
    if not generation_admission.acquire(blocking=False):
        raise HTTPException(503, "生成队列已满，请稍后重试。", headers={"Retry-After": "10"})
    try:
        job_dir = GENERATED_DIR / "template_jobs" / job_id
        create_job(job_dir, request, response)
        source = job_dir / f"source{suffix}"
        source.write_bytes(image.file.read())
        create_generation_job(
            job_id,
            persist_path=job_dir / "generation_job.json",
        )
        threading.Thread(
            target=_run_async_dynamic_generation,
            args=(
                job_id,
                template_id,
                template,
                content,
                source,
                job_dir,
                upload_job_id,
            ),
            daemon=True,
        ).start()
    except Exception:
        generation_admission.release()
        fail_generation_job(job_id, "任务启动失败，请重试。")
        raise
    return {
        "jobId": job_id,
        "async": True,
        "statusUrl": f"/api/generation-jobs/{job_id}",
    }


@app.post("/api/templates/{template_id}/generate", dependencies=[Depends(limit_image_jobs)])
def generate_from_dynamic_template(
    request: Request,
    response: Response,
    template_id: str,
    image: UploadFile = File(...),
    content_json: str = Form("{}", alias="content"),
    upload_job_id: str = Form("", alias="uploadJobId"),
):
    suffix = Path(image.filename or "product.png").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(400, "请上传 PNG、JPG 或 WEBP 商品图片。")
    try:
        template = _load_any_template(template_id)
        content = json.loads(content_json)
        if not isinstance(content, dict):
            raise ValueError("content 必须是 JSON 对象。")
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(400, str(error)) from error

    if upload_job_id:
        require_upload_job(GENERATED_DIR, upload_job_id, request)
    job_id = uuid.uuid4().hex[:12]
    job_dir = GENERATED_DIR / "template_jobs" / job_id
    create_job(job_dir, request, response)
    source = job_dir / f"source{suffix}"
    source.write_bytes(image.file.read())
    try:
        product_path = job_dir / "product_cutout.png"
        product = prepare_product(
            source,
            product_path,
            GENERATED_DIR,
            upload_job_id,
        )
        product_visible_ratio = _visible_alpha_ratio(product)
        product_features = extract_product_features(product)
        product_color = extract_product_color(product)
        width = int(template["canvas"]["width"])
        height = int(template["canvas"]["height"])
        background_path = job_dir / "background_solid.jpg"
        background_config = template.get("background") or {}
        palette = (template.get("style") or {}).get("palette") or []
        background_color = str(
            background_config.get("color") or (palette[0] if palette else "#f5f5f5")
        )
        background = build_textured_background(
            (width, height),
            background_color,
            texture=background_config.get("texture", "none"),
            intensity=background_config.get("textureIntensity", 0.12),
            scale=background_config.get("textureScale", 1.0),
            token=job_id,
        )
        background.save(background_path, quality=94)
        document = instantiate_template(
            template,
            content,
            product_url=_public(product_path),
            background_url=_public(background_path),
            product_size=product.size,
            product_visible_ratio=product_visible_ratio,
            product_color=product_color,
            document_id=f"template_{job_id}",
        )
        decoration_slots = []
        for layer_index, layer in enumerate(template.get("layers", []), start=1):
            if (
                layer.get("type") != "image"
                or layer.get("role") not in GENERATED_IMAGE_ROLES
                or layer.get("assetId")
                or layer.get("src")
            ):
                continue
            bbox = layer.get("bbox") or []
            if not isinstance(bbox, list) or len(bbox) != 4:
                continue
            decoration_slots.append({
                "slotId": str(layer.get("id") or f"decoration_{layer_index}"),
                "role": str(layer.get("role", "decoration")),
                "x": round(float(bbox[0]) * width),
                "y": round(float(bbox[1]) * height),
                "width": max(1, round(float(bbox[2]) * width)),
                "height": max(1, round(float(bbox[3]) * height)),
                "bboxAspect": round(
                    float(bbox[2]) / max(0.000001, float(bbox[3])),
                    6,
                ),
                "position": _slot_position(bbox),
                "importance": str(layer.get("importance", "secondary")),
                "description": str(layer.get("description", "")),
                "rotation": float(layer.get("rotation", 0)),
                "zIndex": int(layer.get("zIndex", 2)),
                "opacity": float(layer.get("opacity", 0.9)),
            })
        template_decorations = {
            str(item.get("id")): item
            for item in (template.get("decorations") or [])
            if isinstance(item, dict) and item.get("id")
        }
        for slot in decoration_slots:
            metadata = template_decorations.get(slot["slotId"], {})
            is_geometric = slot.get("role") == "geometricPattern"
            slot["function"] = str(metadata.get(
                "function",
                "版式几何装饰" if is_geometric else "装饰",
            ))
            slot["kind"] = str(metadata.get(
                "kind",
                "几何图案" if is_geometric else "图形",
            ))
        decoration_intents = [
            {
                "id": slot["slotId"],
                "function": slot.get("function", "装饰"),
                "kind": slot.get("kind", "图形"),
                "importance": slot.get("importance", "secondary"),
                "description": str(slot.get("description", "")),
                    "bbox": [
                        slot.get("x", 0),
                        slot.get("y", 0),
                        slot.get("width", 0),
                        slot.get("height", 0),
                    ],
            }
            for slot in decoration_slots
        ]
        product_title = ""
        for title_key in ("title", "productName", "subtitle", "name"):
            candidate = content.get(title_key)
            if isinstance(candidate, str) and candidate.strip():
                product_title = candidate.strip()
                break
        if not product_title:
            product_title = next(
                (
                    str(value).strip()
                    for value in content.values()
                    if isinstance(value, str) and str(value).strip()
                ),
                "",
            )
        product_context = {
            "name": product_title or "未提供",
            "shape": str(product_features.get("shape", "未知")),
            "mainColorRgb": list(product_features.get("mean_rgb", [])),
        }
        decoration_plan_path = job_dir / "decoration_plan.json"
        decoration_plan = compose_decoration_prompts(
            style=[
                str(item)
                for item in ((template.get("style") or {}).get("adjectives") or [])
            ],
            decorations=decoration_intents,
            product_title=product_title,
            log_path=decoration_plan_path,
            metadata={
                "jobId": job_id,
                "templateId": str(template.get("templateId", template_id)),
            },
            product_context=product_context,
        )
        slot_prompts = {
            item["id"]: item["item"]
            for item in decoration_plan.get("decorations", [])
        }
        decoration_visual_styles = {
            item["id"]: item["style"]
            for item in decoration_plan.get("decorations", [])
        }
        for slot in decoration_slots:
            slot["visualStyle"] = decoration_visual_styles.get(
                str(slot.get("slotId", "")),
                "",
            )
            slot["product"] = dict(product_context)
        decoration_style = "、".join([
            *[
                str(value).strip()
                for value in (
                    (template.get("style") or {}).get("adjectives") or []
                )
                if str(value).strip()
            ],
            str((template.get("style") or {}).get("category", "")).strip(),
            str((template.get("style") or {}).get("tone", "")).strip(),
        ])
        decoration_query = (
            f"装饰视觉风格：{decoration_style or '与模板一致'}。"
            f"当前商品：{product_title or '未提供商品名'}；"
            f"商品轮廓：{product_features.get('shape', '未知')}，"
            f"商品主色RGB={product_features.get('mean_rgb', [])}。"
        )
        decoration_generation_log: dict[str, Any] = {}
        if decoration_slots:
            fill_required_decoration_slots(
                document,
                decoration_slots,
                poster_prompt=decoration_query,
                slot_prompts=slot_prompts,
                palette=palette,
                output_dir=job_dir / "decorations",
                public_prefix=_public(job_dir / "decorations"),
                generation_log=decoration_generation_log,
            )
        _append_decoration_generation_plan(
            decoration_plan_path,
            decoration_slots,
            slot_prompts,
            decoration_query,
            decoration_generation_log,
        )
        preview_path = job_dir / "preview.jpg"
        _render(document).save(preview_path, quality=94)
        return {
            "jobId": job_id,
            "document": document,
            "previewUrl": _public(preview_path),
        }
    except Exception as error:
        raise HTTPException(500, f"模板生成失败：{error}") from error


@app.post("/api/templates/{template_id}/copy")
def generate_dynamic_template_copy(
    request: Request,
    template_id: str,
    job_id: str = Form("", alias="jobId"),
    context: str = Form("{}"),
):
    try:
        template = _load_any_template(template_id)
        context_data = json.loads(context)
        if not isinstance(context_data, dict):
            raise ValueError("context 必须是 JSON 对象。")
        result = generate_template_copy(
            _job_product_path(job_id, GENERATED_DIR, request), template, context_data
        )
        result["jobId"] = job_id
        return result
    except HTTPException:
        raise
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(400, str(error)) from error
    except Exception as error:
        raise HTTPException(502, f"动态模板文案生成失败：{error}") from error


@app.post("/api/templates/{template_id}/copy/refine")
def refine_dynamic_template_copy(request: Request, template_id: str, payload: dict[str, Any]):
    try:
        template = _load_any_template(template_id)
        result = refine_template_copy(
            _job_product_path(str(payload.get("jobId", "")), GENERATED_DIR, request),
            template,
            payload.get("current") if isinstance(payload.get("current"), dict) else {},
            payload.get("feedback") if isinstance(payload.get("feedback"), dict) else {},
        )
        result["jobId"] = str(payload.get("jobId", ""))
        return result
    except HTTPException:
        raise
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except Exception as error:
        raise HTTPException(502, f"动态模板文案修改失败：{error}") from error


@app.post("/api/templates/analyze-reference", dependencies=[Depends(limit_image_jobs)])
def analyze_reference_poster(request: Request, response: Response, image: UploadFile = File(...)):
    suffix = Path(image.filename or "poster.png").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(400, "请上传 PNG、JPG 或 WEBP 参考海报。")
    analysis_dir = GENERATED_DIR / "analysis"
    analysis_dir.mkdir(exist_ok=True)
    job_dir = analysis_dir / uuid.uuid4().hex[:12]
    create_job(job_dir, request, response)
    source = job_dir / f"source{suffix}"
    source.write_bytes(image.file.read())
    try:
        analysis = analyze_reference(source)
        analysis["sourceUrl"] = _public(source)
        return analysis
    except Exception as error:
        raise HTTPException(502, f"参考海报解析失败：{error}") from error


@app.post("/api/templates/instantiate")
def instantiate_poster_template(payload: dict[str, Any]):
    template = payload.get("template")
    content = payload.get("content")
    if not isinstance(template, dict) or not isinstance(content, dict):
        raise HTTPException(400, "需要 template 和 content 两个 JSON 对象。")
    product_url = str(payload.get("productUrl", "")).strip()
    if not product_url:
        raise HTTPException(400, "productUrl 不能为空。")
    product_size_payload = payload.get("productSize")
    product_size = None
    if product_size_payload is not None:
        if (
            not isinstance(product_size_payload, list)
            or len(product_size_payload) != 2
        ):
            raise HTTPException(400, "productSize 必须是 [width, height]。")
        product_size = (int(product_size_payload[0]), int(product_size_payload[1]))
    try:
        product_visible_ratio = float(payload.get("productVisibleRatio", 1.0))
        return instantiate_template(
            template,
            content,
            product_url=product_url,
            background_url=str(payload.get("backgroundUrl", "")),
            product_size=product_size,
            product_visible_ratio=max(0.02, min(1.0, product_visible_ratio)),
            product_color=str(payload.get("productColor", "")).strip() or None,
            document_id=str(payload.get("documentId", "poster_001")),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(400, f"模板实例化失败：{error}") from error


@app.post("/api/render", dependencies=[Depends(limit_image_jobs)])
def render_endpoint(request: Request, document: dict[str, Any]):
    try:
        def resolve_asset(url: str, **_kwargs: Any) -> Path:
            return _checked_asset_path(url, request)

        image = _poster_renderer.render(document, asset_resolver=resolve_asset)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return Response(
            buffer.getvalue(), media_type="image/png",
            headers={"Content-Disposition": 'attachment; filename="poster.png"'},
        )
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(400, f"渲染失败：{error}") from error


@app.post("/api/feedback")
def feedback(payload: dict[str, Any]):
    save_feedback({
        "job_id": payload.get("jobId", ""),
        "template_id": payload.get("templateId", ""),
        "rating": payload.get("rating", 5),
    })
    path = DATA_DIR / "web_feedback.csv"
    exists = path.exists()
    with path.open("a", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["job_id", "template_id", "rating"])
        if not exists:
            writer.writeheader()
        writer.writerow({
            "job_id": payload.get("jobId", ""),
            "template_id": payload.get("templateId", ""),
            "rating": payload.get("rating", 5),
        })
    return {"saved": True}


@app.get("/{full_path:path}", include_in_schema=False)
def frontend(full_path: str):
    """在生产预览模式下由同一个端口提供 Vue 页面。"""
    if not FRONTEND_DIR.is_dir():
        raise HTTPException(
            503,
            "前端尚未构建，请在项目根目录运行 npm run build。",
        )
    requested = (FRONTEND_DIR / full_path).resolve()
    frontend_root = FRONTEND_DIR.resolve()
    if requested != frontend_root and frontend_root not in requested.parents:
        raise HTTPException(404, "页面不存在。")
    if requested.is_file():
        return FileResponse(requested)
    return FileResponse(FRONTEND_DIR / "index.html")


if __name__ == "__main__":
    import os
    import socket
    import subprocess
    import threading
    import uvicorn
    import webbrowser

    def find_free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            return int(probe.getsockname()[1])

    cloud_port = os.getenv("PORT", "").strip()
    if cloud_port:
        print(f"SmartMerch listening on 0.0.0.0:{cloud_port}", flush=True)
        uvicorn.run(app, host="0.0.0.0", port=int(cloud_port))
        raise SystemExit(0)

    preview_port = find_free_port()
    preview_url = f"http://127.0.0.1:{preview_port}/studio"

    def open_preview_without_proxy() -> None:
        edge_candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe",
        ]
        edge = next((path for path in edge_candidates if path.is_file()), None)
        if edge:
            subprocess.Popen([
                str(edge),
                f"--user-data-dir={ROOT / '.preview-browser-profile'}",
                "--no-first-run",
                "--no-default-browser-check",
                "--proxy-server=direct://",
                "--proxy-bypass-list=*",
                f"--app={preview_url}",
            ])
            return
        webbrowser.open(preview_url)

    print(f"SmartMerch preview: {preview_url}", flush=True)
    threading.Timer(1.5, open_preview_without_proxy).start()
    uvicorn.run(app, host="127.0.0.1", port=preview_port)
