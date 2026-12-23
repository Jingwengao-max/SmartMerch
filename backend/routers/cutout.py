"""Product cutout upload and manual refinement routes."""

from __future__ import annotations

import io
import logging
import shutil
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, Response, UploadFile
from PIL import Image, ImageOps

from cloud_persistence import save_job
from cutout_refinement import refine_cutout_with_masks, save_cutout_variants
from layout_engine import extract_product_features
from main import cutout
from services.asset_access import create_job, require_job
from services.job_concurrency import limit_image_jobs


_LOG = logging.getLogger("uvicorn.error")
ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def _job_directory(job_id: str, generated_dir: Path) -> Path:
    if (
        len(job_id) != 12
        or any(character not in "0123456789abcdef" for character in job_id.lower())
    ):
        raise HTTPException(400, "无效的任务编号。")
    job_dir = generated_dir / job_id
    if not job_dir.is_dir():
        raise HTTPException(404, "找不到该任务的商品图片，请重新上传。")
    return job_dir


def create_cutout_router(
    generated_dir: Path,
    public_url: Callable[[Path], str],
) -> APIRouter:
    """Build cutout routes with explicit runtime storage dependencies."""
    router = APIRouter(tags=["cutout"])

    @router.post("/api/cutout", dependencies=[Depends(limit_image_jobs)])
    def cutout_product(
        request: Request, response: Response, background: BackgroundTasks,
        image: UploadFile = File(...),
    ):
        """Cut out an uploaded product and retain a full-size editor image."""
        suffix = Path(image.filename or "product.png").suffix.lower()
        if suffix not in ALLOWED_IMAGE_SUFFIXES:
            raise HTTPException(400, "请上传 PNG、JPG 或 WEBP 图片。")
        job_id = uuid.uuid4().hex[:12]
        job_dir = generated_dir / job_id
        create_job(job_dir, request, response)
        source = job_dir / f"source{suffix}"
        timings = {}
        started = time.perf_counter()
        try:
            with source.open("wb") as stream:
                shutil.copyfileobj(image.file, stream, length=1024 * 1024)
            timings["store"] = round((time.perf_counter() - started) * 1000)
            product_path = job_dir / "product_cutout.png"
            editor_cutout_path = job_dir / "product_cutout_full.png"
            product = cutout(source, product_path, alpha_target=editor_cutout_path, timings=timings)
            feature_start = time.perf_counter()
            features = extract_product_features(product)
            timings["features"] = round((time.perf_counter() - feature_start) * 1000)
            background.add_task(save_job, {
                "job_id": job_id,
                "status": "cutout_ready",
                "image_name": image.filename or "product.png",
                "product_features": features,
            })
            response.headers["Server-Timing"] = ", ".join(
                f"{stage};dur={ms}" for stage, ms in timings.items()
            )
            return {
                "jobId": job_id,
                "imageName": image.filename or "product.png",
                "cutoutUrl": public_url(product_path),
                "editorCutoutUrl": public_url(editor_cutout_path),
                "productFeatures": features,
            }
        except Exception as error:
            _LOG.exception("cutout job=%s failed", job_id)
            raise HTTPException(500, f"自动抠图失败：{error}") from error
        finally:
            _LOG.info("cutout job=%s total_ms=%.0f stages_ms=%s",
                      job_id, (time.perf_counter() - started) * 1000, timings)

    @router.post("/api/jobs/{job_id}/refine-cutout", dependencies=[Depends(limit_image_jobs)])
    def refine_cutout(
        request: Request,
        job_id: str,
        keep_mask: UploadFile = File(...),
        erase_mask: UploadFile = File(...),
    ):
        """Apply painted keep/erase masks to the full-size automatic cutout."""
        job_dir = _job_directory(job_id, generated_dir)
        require_job(job_dir, request)
        sources = sorted(
            path for path in job_dir.glob("source.*")
            if path.suffix.lower() in ALLOWED_IMAGE_SUFFIXES
        )
        if not sources:
            raise HTTPException(404, "找不到任务原图，请重新上传。")
        source_path = sources[0]
        editor_cutout_path = job_dir / "product_cutout_full.png"
        legacy_alpha_path = job_dir / "product_alpha.png"
        alpha_path = editor_cutout_path if editor_cutout_path.is_file() else legacy_alpha_path
        try:
            if not alpha_path.is_file():
                cutout(
                    source_path,
                    job_dir / "product_cutout.png",
                    alpha_target=alpha_path,
                )
            with Image.open(source_path) as opened_source, \
                    Image.open(alpha_path) as opened_auto, \
                    Image.open(io.BytesIO(keep_mask.file.read())) as opened_keep, \
                    Image.open(io.BytesIO(erase_mask.file.read())) as opened_erase:
                refined = refine_cutout_with_masks(
                    ImageOps.exif_transpose(opened_source),
                    opened_auto.copy(),
                    opened_keep.copy(),
                    opened_erase.copy(),
                    feather_radius=max(1.0, min(opened_source.size) * 0.0015),
                )
            output = job_dir / "product_cutout_manual.png"
            refined = save_cutout_variants(refined, editor_cutout_path, output)
            features = extract_product_features(refined)
            return {
                "jobId": job_id,
                "cutoutUrl": public_url(output),
                "editorCutoutUrl": public_url(editor_cutout_path),
                "productFeatures": features,
                "manual": True,
            }
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(400, f"手动修整抠图失败：{error}") from error

    return router
