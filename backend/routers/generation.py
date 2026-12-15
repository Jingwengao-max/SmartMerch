"""Poster generation route and style-specific orchestration."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from PIL import Image

from cloud_persistence import save_job
from collage_poster import (
    evaluate as evaluate_collage,
    generate_assets as generate_collage_assets,
    layered_elements as collage_elements,
)
from layout_engine import extract_product_features
from learned_layout import (
    adaptive_palette,
    build_style_background,
    create_document,
    load_models_for,
    retro_palette,
)
from literary_zine import (
    generate as generate_literary_zine,
    layered_elements as literary_layered_elements,
)
from services.asset_access import create_job, require_upload_job
from services.job_concurrency import limit_image_jobs
from services.product_image import prepare_product


ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def create_generation_router(
    generated_dir: Path,
    public_url: Callable[[Path], str],
    render: Callable[..., Image.Image],
) -> APIRouter:
    """Build poster generation routes with explicit storage and rendering dependencies."""
    router = APIRouter(tags=["generation"])

    @router.post("/api/generate", dependencies=[Depends(limit_image_jobs)])
    def generate(
        request: Request,
        response: Response,
        image: UploadFile = File(...),
        title: str | None = Form(None),
        subtitle: str | None = Form(None),
        name: str | None = Form(None),
        feature: str = Form(""),
        selling_points: str = Form("[]"),
        left_detail: str = Form(""),
        right_detail: str = Form(""),
        footer: str = Form(""),
        launch_text: str = Form("新品上市"),
        badge_text: str = Form("NEW!"),
        price: str = Form(""),
        style: str = Form("editorial"),
        copy_json: str = Form("", alias="copy"),
        upload_job_id: str = Form("", alias="uploadJobId"),
        precut: bool = Form(False),
    ):
        suffix = Path(image.filename or "product.png").suffix.lower()
        if suffix not in ALLOWED_IMAGE_SUFFIXES:
            raise HTTPException(400, "请上传PNG、JPG或WEBP图片。")
        if upload_job_id:
            require_upload_job(generated_dir, upload_job_id, request)
        job_id = uuid.uuid4().hex[:12]
        job_dir = generated_dir / job_id
        create_job(job_dir, request, response)
        source = job_dir / f"source{suffix}"
        source.write_bytes(image.file.read())
        try:
            resolved_title = (title or name or "新品上市").strip()
            resolved_subtitle = (subtitle or feature or "让美好融入日常").strip()
            try:
                parsed_points = json.loads(selling_points)
            except json.JSONDecodeError as error:
                raise ValueError("selling_points 必须是 JSON 数组。") from error
            if not isinstance(parsed_points, list):
                raise ValueError("selling_points 必须是 JSON 数组。")
            normalized_points = [
                str(point).strip()[:60]
                for point in parsed_points
                if str(point).strip()
            ][:3]
            if not normalized_points:
                normalized_points = [
                    point.strip()
                    for point in (left_detail, right_detail)
                    if point.strip()
                ][:3]
            copy_data: dict[str, Any] = {}
            if copy_json.strip():
                try:
                    parsed_copy = json.loads(copy_json)
                except json.JSONDecodeError as error:
                    raise ValueError("copy 必须是 JSON 对象。") from error
                if not isinstance(parsed_copy, dict):
                    raise ValueError("copy 必须是 JSON 对象。")
                copy_data = {str(key): value for key, value in parsed_copy.items()}
            else:
                copy_data = {
                    "title": resolved_title,
                    "subtitle": resolved_subtitle,
                    "sellingPoints": normalized_points,
                    "footer": footer,
                    "launchText": launch_text,
                    "badgeText": badge_text,
                }
            product_path = job_dir / "product_cutout.png"
            product = prepare_product(
                source,
                product_path,
                generated_dir,
                upload_job_id,
                precut=precut,
            )
            features = extract_product_features(product)
            mean = tuple(features["mean_rgb"])
            if style == "literary":
                literary_path = job_dir / "literary_zine.jpg"
                try:
                    literary = generate_literary_zine(literary_path, copy_data, mean)
                except RuntimeError as error:
                    raise HTTPException(503, str(error)) from error
                literary_url = public_url(literary_path)
                product_name = str(
                    copy_data.get("theme")
                    or copy_data.get("name")
                    or "文艺刊物海报"
                )
                document = {
                    "id": f"{job_id}_literary",
                    "name": "文艺 · 极简刊物",
                    "productName": product_name,
                    "templateId": "literary-minimal-zine-v1",
                    "backgroundProvider": "layered-literary-zine",
                    "generationPrompt": literary["prompt"],
                    "designRecipe": literary["recipe"],
                    "qualityGate": literary["quality"],
                    "canvas": {
                        "width": 1080,
                        "height": 1800,
                        "backgroundColor": "#f1eadb",
                    },
                    "elements": literary_layered_elements(
                        literary_url,
                        public_url(product_path),
                        product.size,
                        literary["recipe"],
                    ),
                }
                preview_path = job_dir / "literary_preview.jpg"
                render(document).save(preview_path, quality=94)
                document["previewUrl"] = public_url(preview_path)
                save_job({
                    "job_id": job_id,
                    "status": "complete",
                    "style": style,
                    "image_name": image.filename or "product.png",
                    "product_features": features,
                    "candidate_count": 1,
                    "document": [document],
                })
                return {
                    "jobId": job_id,
                    "input": {"style": style, "copy": copy_data},
                    "productFeatures": features,
                    "candidates": [document],
                }
            if style == "collage":
                collage = generate_collage_assets(job_dir, product, copy_data, mean)
                recipe = collage["recipe"]
                elements = collage_elements(
                    public_url(collage["paperPath"]),
                    public_url(collage["tornPath"]),
                    public_url(product_path),
                    collage["productSize"],
                    recipe,
                )
                quality = evaluate_collage(recipe, elements)
                document = {
                    "id": f"{job_id}_collage",
                    "name": "质感 · 不完美印刷",
                    "productName": str(copy_data.get("title") or "质感商品海报"),
                    "templateId": "imperfect-collage-v1",
                    "backgroundProvider": "local-imperfect-collage",
                    "designRecipe": recipe,
                    "qualityGate": quality,
                    "canvas": {
                        "width": 1080,
                        "height": 1440,
                        "backgroundColor": "#F4F0E6",
                    },
                    "elements": elements,
                }
                preview_path = job_dir / "collage_preview.jpg"
                render(document).save(preview_path, quality=94)
                document["previewUrl"] = public_url(preview_path)
                save_job({
                    "job_id": job_id,
                    "status": "complete",
                    "style": style,
                    "image_name": image.filename or "product.png",
                    "product_features": features,
                    "candidate_count": 1,
                    "document": [document],
                })
                return {
                    "jobId": job_id,
                    "input": {"style": style, "copy": copy_data},
                    "productFeatures": features,
                    "candidates": [document],
                }
            try:
                style_models = load_models_for(style)
            except ValueError as error:
                raise HTTPException(400, str(error)) from error
            documents = []
            for index, style_model in enumerate(style_models):
                paper = str(style_model.get("style", {}).get("paper", "#faf5ed"))
                background_path = job_dir / f"learned_background_{index}.jpg"
                build_style_background(
                    background_path,
                    retro_palette(mean) if style == "retro" else adaptive_palette(mean, paper),
                    product,
                    style_model,
                    style_key=style,
                    variant_index=index,
                )
                document = create_document(
                    job_id=job_id,
                    product_url=public_url(product_path),
                    background_url=public_url(background_path),
                    product_size=product.size,
                    mean_rgb=mean,
                    copy=copy_data,
                    style=style,
                    model=style_model,
                    variant_index=index,
                    variant_count=len(style_models),
                )
                preview_path = job_dir / f"preview_learned_{index}.jpg"
                render(document).save(preview_path, quality=94)
                document["previewUrl"] = public_url(preview_path)
                documents.append(document)
            (job_dir / "documents.json").write_text(
                json.dumps(documents, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            save_job({
                "job_id": job_id,
                "status": "complete",
                "style": style,
                "image_name": image.filename or "product.png",
                "product_features": features,
                "candidate_count": len(documents),
                "document": documents,
            })
            return {
                "jobId": job_id,
                "input": {
                    "name": resolved_title,
                    "feature": feature,
                    "sellingPoints": normalized_points,
                    "footer": footer,
                    "launchText": launch_text,
                    "badgeText": badge_text,
                    "style": style,
                    "price": price,
                    "copy": copy_data,
                },
                "productFeatures": features,
                "candidates": documents,
            }
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(500, str(error)) from error

    return router
