"""Copy analysis, generation, translation, and refinement routes."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from ai_copywriter import (
    analyze_with_ai,
    configured as ai_configured,
    local_suggestions,
    refine_with_ai,
    translate_with_ai,
)
from style_specs import STYLE_SPECS


ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


from services.asset_access import require_job


def _job_product_path(job_id: str, generated_dir: Path, request: Request) -> Path:
    if (
        len(job_id) != 12
        or any(character not in "0123456789abcdef" for character in job_id.lower())
    ):
        raise HTTPException(400, "无效的任务编号。")
    require_job(generated_dir / job_id, request)
    path = generated_dir / job_id / "product_cutout.png"
    if not path.is_file():
        raise HTTPException(404, "找不到该任务的商品图片，请重新上传。")
    return path


def _feedback_instruction(feedback: Any, style: str = "editorial") -> str:
    """Convert non-empty per-field feedback into a precise model instruction."""
    if not isinstance(feedback, dict):
        return ""
    spec = STYLE_SPECS.get(style) or STYLE_SPECS["editorial"]
    lines: list[str] = []
    for field in spec["fields"]:
        key = field["key"]
        if field["kind"] == "list":
            values = feedback.get(key)
            if not isinstance(values, (list, tuple)):
                continue
            for index, item in enumerate(values[: field.get("maxItems", 3)], start=1):
                value = str(item or "").strip()[:80]
                if value:
                    lines.append(f"- {field['label']} {index}：{value}")
            continue
        value = str(feedback.get(key, "") or "").strip()[:80]
        if value:
            lines.append(f"- {field['label']}：{value}")
    if not lines:
        return ""
    return "请只修改下面这些条目，其余条目必须原样保留：\n" + "\n".join(lines)


def create_copywriting_router(generated_dir: Path) -> APIRouter:
    """Build copywriting routes with an explicit runtime storage dependency."""
    router = APIRouter(tags=["copywriting"])

    @router.post("/api/analyze-copy")
    def analyze_copy(image: UploadFile = File(...)):
        suffix = Path(image.filename or "product.jpg").suffix.lower()
        if suffix not in ALLOWED_IMAGE_SUFFIXES:
            raise HTTPException(400, "请上传PNG、JPG或WEBP图片。")
        temporary = generated_dir / f"copy_{uuid.uuid4().hex[:12]}{suffix}"
        temporary.write_bytes(image.file.read())
        try:
            if ai_configured():
                return analyze_with_ai(temporary)
            return local_suggestions(temporary)
        except Exception as error:
            raise HTTPException(502, f"AI识别失败：{error}") from error
        finally:
            temporary.unlink(missing_ok=True)

    @router.post("/api/copy")
    def generate_copy(
        request: Request,
        job_id: str = Form("", alias="jobId"),
        name: str = Form(""),
        feature: str = Form(""),
        selling_points: str = Form("[]"),
        footer: str = Form(""),
        launch_text: str = Form("新品上市"),
        badge_text: str = Form("NEW!"),
        style: str = Form("editorial"),
        context: str = Form(""),
    ):
        """Generate three copy suggestions from the cutout and known fields."""
        path = _job_product_path(job_id, generated_dir, request)
        try:
            points = json.loads(selling_points)
            if not isinstance(points, list):
                points = []
        except json.JSONDecodeError:
            points = []
        if not ai_configured():
            result = local_suggestions(path)
            result["jobId"] = job_id
            return result
        known: dict[str, Any] = {}
        if context.strip():
            try:
                parsed_context = json.loads(context)
            except json.JSONDecodeError as error:
                raise HTTPException(400, "context 必须是 JSON 对象。") from error
            if not isinstance(parsed_context, dict):
                raise HTTPException(400, "context 必须是 JSON 对象。")
            known = {
                str(key): value
                for key, value in parsed_context.items()
                if value not in (None, "")
            }
        else:
            known = {
                "英文商品名": name.strip(),
                "中文商品名": feature.strip(),
                "用户卖点": "；".join(
                    str(point).strip() for point in points[:3] if str(point).strip()
                ),
                "品牌口号": footer.strip(),
                "右上标签": launch_text.strip(),
                "徽章文字": badge_text.strip(),
            }
        try:
            result = analyze_with_ai(path, known, style)
            result["jobId"] = job_id
            return result
        except Exception as error:
            raise HTTPException(502, f"AI文案生成失败：{error}") from error

    @router.post("/api/translate")
    def translate_product_name(payload: dict[str, Any]):
        """Translate a product name with the configured unified AI model."""
        chinese_name = str(payload.get("text", "")).strip()
        if not chinese_name:
            raise HTTPException(400, "请输入中文商品名。")
        if not ai_configured():
            raise HTTPException(503, "尚未配置 AI 模型接口。")
        try:
            return {
                "source": chinese_name,
                "translation": translate_with_ai(chinese_name),
                "model": os.getenv("AI_MODEL", "qwen3-vl-plus"),
            }
        except Exception as error:
            raise HTTPException(502, f"AI翻译失败：{error}") from error

    @router.post("/api/copy/refine")
    def refine_copy(request: Request, payload: dict[str, Any]):
        """Refine one copy candidate from structured or legacy feedback."""
        job_id = str(payload.get("jobId", ""))
        style = str(payload.get("style", "editorial"))
        current = payload.get("current")
        instruction = (
            str(payload.get("instruction", "")).strip()
            or _feedback_instruction(payload.get("feedback"), style)
        )
        if not isinstance(current, dict) or not instruction:
            raise HTTPException(400, "需要当前文案和修改意见。")
        if not ai_configured():
            raise HTTPException(503, "尚未配置视觉模型，暂时无法按意见修改。")
        try:
            result = refine_with_ai(
                _job_product_path(job_id, generated_dir, request),
                current,
                instruction,
                style,
            )
            result["jobId"] = job_id
            return result
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(502, f"AI文案修改失败：{error}") from error

    return router
