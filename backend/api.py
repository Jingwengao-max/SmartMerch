"""商品图到可编辑海报的完整Web API。"""

from __future__ import annotations

import csv
import io
import json
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw, ImageFilter

from ai_copywriter import (
    analyze_with_ai,
    configured as ai_configured,
    local_suggestions,
    refine_with_ai,
    translate_with_ai,
)
from background_texture import build_textured_background
from cutout_refinement import refine_cutout_with_masks, save_cutout_variants
from font_catalog import public_font_catalog
from decoration_catalog import (
    LIBRARY_DIR as DECORATION_LIBRARY_DIR,
)
from decoration_service import fill_required_decoration_slots
from decoration_generator import configured as image_generation_configured
from decoration_prompt import compose_decoration_prompts
from layout_engine import CANVAS, extract_product_features, load_font
from learned_layout import (
    adaptive_palette,
    build_style_background,
    create_document,
    load_model,
    load_model_for,
    load_models_for,
    retro_palette,
)
from main import cutout
from literary_zine import (
    generate as generate_literary_zine,
    layered_elements as literary_layered_elements,
)
from collage_poster import (
    evaluate as evaluate_collage,
    generate_assets as generate_collage_assets,
    layered_elements as collage_elements,
)
from poster_design_adapter import normalize_template
from poster_design_source import (
    STATIC_DIR as POSTER_DESIGN_STATIC_DIR,
    available as poster_design_available,
    list_templates as list_poster_design_templates,
    load_template as load_poster_design_template,
)
from text_layout import measure_text_layout, measure_vertical_text_layout
from poster_analyzer import analyze_reference
from quality_evaluator import evaluate_document
from style_specs import STYLE_SPECS
from cloud_persistence import cloud_persistence_configured, save_feedback, save_job
from template_compiler import compile_analysis
from template_copywriter import generate_template_copy, refine_template_copy
from template_instantiate import instantiate_template
from template_store import (
    list_templates as list_dynamic_templates,
    load_template as load_dynamic_template,
    save_template as save_dynamic_template,
)

from auth import router as auth_router
from db import init_db, WORKS_DIR
from works import router as works_router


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
RUNTIME_DIR = Path(os.getenv("SMARTMERCH_RUNTIME_DIR", str(ROOT))).expanduser().resolve()
GENERATED_DIR = RUNTIME_DIR / "generated"
DATA_DIR = RUNTIME_DIR / "data"
DYNAMIC_TEMPLATE_DIR = GENERATED_DIR / "templates"
GENERATED_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)
DYNAMIC_TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
WORKS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="AI商品海报工作室", version="1.0.0")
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
app.mount("/generated", StaticFiles(directory=GENERATED_DIR), name="generated")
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
app.mount("/works-static", StaticFiles(directory=WORKS_DIR), name="works-static")
app.include_router(auth_router)
app.include_router(works_router)
init_db()


def _public(path: Path) -> str:
    return f"/generated/{path.relative_to(GENERATED_DIR).as_posix()}"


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
    # 作品持久化资源：默认 WORKS_DIR，保存时可指向 staging 目录用于渲染预览。
    if url.startswith("/works-static/"):
        base = works_root if works_root is not None else WORKS_DIR
        resolved = (base / Path(url[len("/works-static/"):])).resolve()
        if base.resolve() not in resolved.parents:
            raise ValueError("非法资源路径。")
        return resolved
    roots = {
        "/generated/": GENERATED_DIR,
        "/decorations/": DECORATION_LIBRARY_DIR,
        "/poster-design-static/": POSTER_DESIGN_STATIC_DIR,
    }
    for prefix, root in roots.items():
        if not url.startswith(prefix):
            continue
        resolved = (root / Path(url[len(prefix):])).resolve()
        if root.resolve() not in resolved.parents:
            raise ValueError("非法资源路径。")
        return resolved
    raise ValueError("只允许渲染本系统、作品或 poster-design 的本地资源。")


def _text_box(text: str, font_size: int, max_width: int) -> tuple[int, int]:
    font = load_font(font_size)
    box = ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), text, font=font)
    return min(max_width, max(80, box[2] - box[0] + 12)), max(48, box[3] - box[1] + 16)


def _document(job_id: str, index: int, template: dict[str, Any], candidate: dict[str, Any],
              product_url: str, background_url: str, title: str, subtitle: str,
              price: str, provider: str) -> dict[str, Any]:
    product_rect = candidate["product_rect"]
    title_rect = candidate["title_rect"]
    subtitle_rect = candidate["subtitle_rect"]
    title_width, title_height = _text_box(title, candidate["title_font"].size, 900)
    subtitle_width, subtitle_height = _text_box(subtitle, candidate["subtitle_font"].size, 900)
    elements = [
        {
            "id": "product", "type": "image", "role": "product", "src": product_url,
            "x": product_rect[0], "y": product_rect[1],
            "width": product_rect[2] - product_rect[0], "height": product_rect[3] - product_rect[1],
            "rotation": 0, "zIndex": 2,
        },
        {
            "id": "title", "type": "text", "role": "title", "content": title,
            "x": title_rect[0], "y": title_rect[1], "width": title_width, "height": title_height,
            "fontSize": candidate["title_font"].size, "fontWeight": 700,
            "color": "#3d3037", "rotation": 0, "zIndex": 3,
        },
        {
            "id": "subtitle", "type": "text", "role": "subtitle", "content": subtitle,
            "x": subtitle_rect[0], "y": subtitle_rect[1], "width": subtitle_width, "height": subtitle_height,
            "fontSize": candidate["subtitle_font"].size, "fontWeight": 400,
            "color": "#765f6b", "rotation": 0, "zIndex": 3,
        },
    ]
    if price.strip():
        elements.append({
            "id": "price", "type": "text", "role": "price", "content": price.strip(),
            "x": 790, "y": 1190, "width": 220, "height": 82,
            "fontSize": 60, "fontWeight": 700, "color": "#b94767", "rotation": 0, "zIndex": 4,
        })
    document = {
        "id": f"{job_id}_{index}",
        "name": template.get("name", template["id"]),
        "templateId": template["id"],
        "backgroundProvider": provider,
        "canvas": {"width": CANVAS[0], "height": CANVAS[1], "backgroundImage": background_url},
        "elements": elements,
        "layoutScore": candidate["score"],
        "layoutScoreParts": candidate["score_parts"],
    }
    document["quality"] = evaluate_document(document)
    return document


def _rotated_layer(
    layer: Image.Image,
    rotation: float,
) -> Image.Image:
    if not rotation:
        return layer
    return layer.rotate(
        -rotation,
        expand=True,
        resample=Image.Resampling.BICUBIC,
    )


def _composite_element(
    poster: Image.Image,
    layer: Image.Image,
    x: int,
    y: int,
    width: int,
    height: int,
    rotation: float,
) -> None:
    rotated = _rotated_layer(layer, rotation)
    paste_x = round(x + width / 2 - rotated.width / 2)
    paste_y = round(y + height / 2 - rotated.height / 2)
    poster.alpha_composite(rotated, (paste_x, paste_y))


def _render(document: dict[str, Any], *, works_root: Path | None = None) -> Image.Image:
    canvas = document["canvas"]
    size = (int(canvas["width"]), int(canvas["height"]))
    background_url = canvas.get("backgroundImage")
    if background_url:
        with Image.open(_asset_path(background_url, works_root=works_root)) as opened:
            poster = opened.convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    else:
        poster = Image.new("RGBA", size, canvas.get("backgroundColor", "#f8f4f5"))

    for element in sorted(document.get("elements", []), key=lambda item: item.get("zIndex", 0)):
        x, y = round(float(element["x"])), round(float(element["y"]))
        width, height = max(1, round(float(element["width"]))), max(1, round(float(element["height"])))
        if element["type"] == "image":
            with Image.open(_asset_path(element["src"], works_root=works_root)) as opened:
                source_layer = opened.convert("RGBA")
                crop = element.get("crop")
                if isinstance(crop, dict):
                    try:
                        crop_width = max(0.001, min(1.0, float(crop.get("width", 1))))
                        crop_height = max(0.001, min(1.0, float(crop.get("height", 1))))
                        crop_x = max(0.0, min(1.0 - crop_width, float(crop.get("x", 0))))
                        crop_y = max(0.0, min(1.0 - crop_height, float(crop.get("y", 0))))
                        source_layer = source_layer.crop((
                            round(crop_x * source_layer.width),
                            round(crop_y * source_layer.height),
                            round((crop_x + crop_width) * source_layer.width),
                            round((crop_y + crop_height) * source_layer.height),
                        ))
                    except (TypeError, ValueError):
                        pass
                layer = source_layer.resize((width, height), Image.Resampling.LANCZOS)
            if element.get("flipX"):
                layer = layer.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            if element.get("flipY"):
                layer = layer.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            if element.get("blur"):
                layer = layer.filter(ImageFilter.GaussianBlur(float(element["blur"])))
            opacity = max(0.0, min(1.0, float(element.get("opacity", 1))))
            if opacity < 0.999:
                alpha = layer.getchannel("A").point(lambda value: round(value * opacity))
                layer.putalpha(alpha)
            rotation = float(element.get("rotation", 0))
            if element.get("role") == "product":
                shadow = Image.new("RGBA", size, (0, 0, 0, 0))
                silhouette = Image.new("RGBA", layer.size, (40, 28, 34, 0))
                silhouette.putalpha(layer.getchannel("A").point(lambda value: round(value * 0.16)))
                silhouette = _rotated_layer(silhouette, rotation)
                shadow.alpha_composite(
                    silhouette,
                    (
                        round(x + width / 2 - silhouette.width / 2 + 18),
                        round(y + height / 2 - silhouette.height / 2 + 24),
                    ),
                )
                poster = Image.alpha_composite(poster, shadow.filter(ImageFilter.GaussianBlur(22)))
            _composite_element(poster, layer, x, y, width, height, rotation)
        elif element["type"] == "shape" and element.get("shape") == "rect":
            fill = str(element.get("fill", "#ffffff"))
            rgb = tuple(int(fill[index:index + 2], 16) for index in (1, 3, 5))
            alpha = round(float(element.get("opacity", 0.5)) * 255)
            layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            ImageDraw.Draw(layer).rounded_rectangle(
                (0, 0, width - 1, height - 1),
                radius=int(element.get("radius", 16)),
                fill=(*rgb, alpha),
            )
            _composite_element(
                poster,
                layer,
                x,
                y,
                width,
                height,
                float(element.get("rotation", 0)),
            )
        elif element["type"] == "shape" and element.get("shape") == "soft-shadow":
            fill = str(element.get("fill", "#ffffff"))
            rgb = tuple(int(fill[index:index + 2], 16) for index in (1, 3, 5))
            alpha = round(float(element.get("opacity", 0.18)) * 255)
            blur = int(element.get("blur", 20))
            # 图层要比晕影本身大，否则模糊会被边界裁成方块。
            pad = blur * 2
            layer = Image.new("RGBA", (width + pad * 2, height + pad * 2), (0, 0, 0, 0))
            ImageDraw.Draw(layer).ellipse(
                (pad, pad, pad + width - 1, pad + height - 1), fill=(*rgb, alpha)
            )
            layer = layer.filter(ImageFilter.GaussianBlur(blur))
            _composite_element(
                poster,
                layer,
                x - pad,
                y - pad,
                width + pad * 2,
                height + pad * 2,
                float(element.get("rotation", 0)),
            )
        elif element["type"] == "shape" and element.get("shape") == "tech-corner":
            fill = str(element.get("fill", "#7e409d"))
            rgb = tuple(int(fill[index:index + 2], 16) for index in (1, 3, 5))
            alpha = round(float(element.get("opacity", 1.0)) * 255)
            layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            shape_draw = ImageDraw.Draw(layer)
            arm = max(4, round(min(width, height) * 0.34))
            line_width = max(1, round(min(width, height) * 0.1))
            color = (*rgb, alpha)
            shape_draw.line((0, 0, arm, 0), fill=color, width=line_width)
            shape_draw.line((0, 0, 0, arm), fill=color, width=line_width)
            shape_draw.line((width - 1, 0, width - 1 - arm, 0), fill=color, width=line_width)
            shape_draw.line((width - 1, 0, width - 1, arm), fill=color, width=line_width)
            shape_draw.line((0, height - 1, arm, height - 1), fill=color, width=line_width)
            shape_draw.line((0, height - 1, 0, height - 1 - arm), fill=color, width=line_width)
            shape_draw.line((width - 1, height - 1, width - 1 - arm, height - 1), fill=color, width=line_width)
            shape_draw.line((width - 1, height - 1, width - 1, height - 1 - arm), fill=color, width=line_width)
            dot = max(2, round(min(width, height) * 0.1))
            shape_draw.ellipse(
                (width / 2 - dot, height / 2 - dot, width / 2 + dot, height / 2 + dot),
                fill=color,
            )
            _composite_element(
                poster,
                layer,
                x,
                y,
                width,
                height,
                float(element.get("rotation", 0)),
            )
        elif element["type"] == "text":
            layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(layer)
            font = load_font(
                int(element.get("fontSize", 40)),
                int(element.get("fontWeight", 400)),
                element.get("fontFamily"),
            )
            content = str(element.get("content", ""))
            align = element.get("textAlign", "left")
            line_height = int(element.get("lineHeight") or round(font.size * 1.18))
            spacing = float(element.get("letterSpacing") or 0)
            line_spacings = element.get("lineSpacings") or []
            color = element.get("color", "#222222")
            weight = int(element.get("fontWeight", 400))
            if weight >= 600:
                # 黑体大标题按字号加粗，避免只描 1px 看不出来。
                stroke = max(1, round(font.size / 90)) if element.get("fontFamily") == "hei" else 1
            else:
                stroke = 0
            lines = content.splitlines() or [""]
            vertical_align = element.get("verticalAlign", "top")
            if element.get("writingMode") == "vertical":
                vertical = measure_vertical_text_layout(
                    draw,
                    content,
                    font,
                    available_height=height,
                    column_gap=line_height,
                    letter_spacing=spacing,
                    stroke_width=stroke,
                )
                if vertical_align == "middle":
                    block_top = max(0.0, (height - vertical.height) / 2)
                elif vertical_align == "bottom":
                    block_top = max(0.0, height - vertical.height)
                else:
                    block_top = 0.0
                if align == "center":
                    column_right = max(0.0, (width + vertical.width) / 2)
                elif align == "right":
                    column_right = width
                else:
                    column_right = vertical.width
                for column in vertical.columns:
                    column_left = column_right - column.width
                    cursor_y = block_top
                    for character in column.characters:
                        char_width = character.right - character.left
                        char_height = character.bottom - character.top
                        origin_x = (
                            column_left
                            + max(0.0, (column.width - char_width) / 2)
                            - character.left
                        )
                        origin_y = cursor_y - character.top
                        draw.text(
                            (origin_x, origin_y),
                            character.character,
                            font=font,
                            fill=color,
                            stroke_width=stroke, stroke_fill=color,
                        )
                        cursor_y += max(font.size, char_height) + spacing
                    column_right = column_left - vertical.column_gap
            else:
                layout = measure_text_layout(
                    draw,
                    content,
                    font,
                    line_height=line_height,
                    letter_spacing=spacing,
                    line_spacings=line_spacings,
                    stroke_width=stroke,
                )
                if vertical_align == "middle":
                    block_top = max(0.0, (height - layout.height) / 2)
                elif vertical_align == "bottom":
                    block_top = max(0.0, height - layout.height)
                else:
                    block_top = 0.0
                for line_index, (line, measured) in enumerate(zip(
                    lines,
                    layout.lines,
                )):
                    span = measured.width
                    if align == "center":
                        line_left = max(0.0, (width - span) / 2)
                    elif align == "right":
                        line_left = max(0.0, width - span)
                    else:
                        line_left = 0.0
                    line_top = block_top + line_index * layout.line_height
                    origin_x = line_left - measured.left
                    origin_y = line_top - measured.top
                    if measured.cursor_positions:
                        for character, cursor in zip(
                            line,
                            measured.cursor_positions,
                        ):
                            draw.text(
                                (origin_x + cursor, origin_y),
                                character,
                                font=font,
                                fill=color,
                                stroke_width=stroke, stroke_fill=color,
                            )
                    else:
                        draw.text(
                            (origin_x, origin_y),
                            line,
                            font=font,
                            fill=color,
                            stroke_width=stroke, stroke_fill=color,
                        )
            opacity = max(0.0, min(1.0, float(element.get("opacity", 1))))
            if opacity < 0.999:
                alpha = layer.getchannel("A").point(lambda value: round(value * opacity))
                layer.putalpha(alpha)
            _composite_element(
                poster,
                layer,
                x,
                y,
                width,
                height,
                float(element.get("rotation", 0)),
            )
    return poster.convert("RGB")


@app.get("/")
def index():
    index_file = WEB_DIR / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return {
        "name": "SmartMerch Poster API",
        "status": "ok",
        "docs": "/docs",
        "health": "/api/health",
    }


@app.get("/api/health")
def health():
    import os

    layout_model = load_model()

    return {
        "status": "ok",
        "copywriterAi": ai_configured(),
        "imageGeneration": image_generation_configured(),
        "literaryLocalPaper": True,
        "database": cloud_persistence_configured(),
        "runtimeDirectory": str(RUNTIME_DIR),
        "aiModel": os.getenv("AI_MODEL", "qwen3-vl-plus"),
        "posterDesign": poster_design_available(),
        "layoutModel": layout_model["modelType"],
        "layoutModelVersion": layout_model["modelVersion"],
        "layoutTrainingSamples": layout_model["trainedSamples"],
    }


@app.get("/api/styles")
def list_styles():
    """前端据此动态渲染每个风格的文案条目。"""
    return {
        "styles": [
            {
                "key": key,
                "label": spec["label"],
                "fields": [
                    {
                        "key": field["key"],
                        "label": field["label"],
                        "kind": field["kind"],
                        "maxChars": field.get("maxChars", 30),
                        "maxItems": field.get("maxItems", 1),
                        "generated": field.get("generated", True),
                    }
                    for field in spec["fields"]
                ],
            }
            for key, spec in STYLE_SPECS.items()
        ]
    }


@app.get("/api/fonts")
def list_fonts():
    """可供模板分析、文案字段和图层编辑器选择的字体。"""
    return {"fonts": public_font_catalog()}


@app.post("/api/cutout")
async def cutout_product(image: UploadFile = File(...)):
    """SmartMerch 上传步骤使用：抠图并返回可直接预览的透明 PNG。"""
    suffix = Path(image.filename or "product.png").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(400, "请上传 PNG、JPG 或 WEBP 图片。")
    job_id = uuid.uuid4().hex[:12]
    job_dir = GENERATED_DIR / job_id
    job_dir.mkdir(parents=True)
    source = job_dir / f"source{suffix}"
    source.write_bytes(await image.read())
    try:
        product_path = job_dir / "product_cutout.png"
        editor_cutout_path = job_dir / "product_cutout_full.png"
        product = cutout(
            source,
            product_path,
            alpha_target=editor_cutout_path,
        )
        features = extract_product_features(product)
        save_job({
            "job_id": job_id,
            "status": "cutout_ready",
            "image_name": image.filename or "product.png",
            "product_features": features,
        })
        return {
            "jobId": job_id,
            "imageName": image.filename or "product.png",
            "cutoutUrl": _public(product_path),
            "editorCutoutUrl": _public(editor_cutout_path),
            "productFeatures": features,
        }
    except Exception as error:
        raise HTTPException(500, f"自动抠图失败：{error}") from error


def _job_directory(job_id: str) -> Path:
    if (
        len(job_id) != 12
        or any(character not in "0123456789abcdef" for character in job_id.lower())
    ):
        raise HTTPException(400, "无效的任务编号。")
    job_dir = GENERATED_DIR / job_id
    if not job_dir.is_dir():
        raise HTTPException(404, "找不到该任务的商品图片，请重新上传。")
    return job_dir


@app.post("/api/jobs/{job_id}/refine-cutout")
async def refine_cutout(
    job_id: str,
    keep_mask: UploadFile = File(...),
    erase_mask: UploadFile = File(...),
):
    """Apply user-painted keep/erase masks to the full-size automatic alpha."""
    job_dir = _job_directory(job_id)
    sources = sorted(
        path for path in job_dir.glob("source.*")
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
    )
    if not sources:
        raise HTTPException(404, "找不到任务原图，请重新上传。")
    source_path = sources[0]
    editor_cutout_path = job_dir / "product_cutout_full.png"
    legacy_alpha_path = job_dir / "product_alpha.png"
    alpha_path = (
        editor_cutout_path
        if editor_cutout_path.is_file()
        else legacy_alpha_path
    )
    try:
        if not alpha_path.is_file():
            cutout(
                source_path,
                job_dir / "product_cutout.png",
                alpha_target=alpha_path,
            )
        with Image.open(source_path) as opened_source, \
                Image.open(alpha_path) as opened_auto, \
                Image.open(io.BytesIO(await keep_mask.read())) as opened_keep, \
                Image.open(io.BytesIO(await erase_mask.read())) as opened_erase:
            refined = refine_cutout_with_masks(
                opened_source.copy(),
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
            "cutoutUrl": _public(output),
            "editorCutoutUrl": _public(editor_cutout_path),
            "productFeatures": features,
            "manual": True,
        }
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(400, f"手动修整抠图失败：{error}") from error


@app.get("/api/ai-models")
def ai_models():
    """列出当前 OpenAI 兼容网关公开的模型名称，不返回 API Key。"""
    import os
    import requests

    base = os.getenv("AI_API_URL", "").strip().rstrip("/")
    key = os.getenv("AI_API_KEY", "").strip()
    if not base or not key:
        raise HTTPException(400, "尚未配置 AI_API_URL 或 AI_API_KEY。")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    try:
        response = requests.get(
            f"{base}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=30,
        )
        if not response.ok:
            raise HTTPException(response.status_code, response.text[:800])
        payload = response.json()
        models = payload.get("data", payload)
        ids = [item.get("id") for item in models if isinstance(item, dict) and item.get("id")]
        return {"models": ids}
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(502, f"读取模型列表失败：{error}") from error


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


@app.post("/api/analyze-copy")
async def analyze_copy(image: UploadFile = File(...)):
    suffix = Path(image.filename or "product.jpg").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(400, "请上传PNG、JPG或WEBP图片。")
    temporary = GENERATED_DIR / f"copy_{uuid.uuid4().hex[:12]}{suffix}"
    temporary.write_bytes(await image.read())
    try:
        if ai_configured():
            return analyze_with_ai(temporary)
        return local_suggestions(temporary)
    except Exception as error:
        raise HTTPException(502, f"AI识别失败：{error}") from error
    finally:
        temporary.unlink(missing_ok=True)


def _job_product_path(job_id: str) -> Path:
    if len(job_id) != 12 or any(character not in "0123456789abcdef" for character in job_id.lower()):
        raise HTTPException(400, "无效的任务编号。")
    path = GENERATED_DIR / job_id / "product_cutout.png"
    if not path.is_file():
        raise HTTPException(404, "找不到该任务的商品图片，请重新上传。")
    return path


@app.post("/api/copy")
async def generate_copy(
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
    """结合抠图与用户已填信息生成三组文案建议。"""
    path = _job_product_path(job_id)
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
        known = {str(key): value for key, value in parsed_context.items() if value not in (None, "")}
    else:
        known = {
            "英文商品名": name.strip(),
            "中文商品名": feature.strip(),
            "用户卖点": "；".join(str(point).strip() for point in points[:3] if str(point).strip()),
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


@app.post("/api/translate")
def translate_product_name(payload: dict[str, Any]):
    """使用统一 AI 模型翻译商品名，不读取或上传商品图片。"""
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


@app.post("/api/copy/refine")
def refine_copy(payload: dict[str, Any]):
    """根据用户意见仅调整一组文案，其他候选不变。

    支持两种入参：逐条填写的 `feedback`（推荐），或一句自然语言 `instruction`（兼容旧前端）。
    """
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
        result = refine_with_ai(_job_product_path(job_id), current, instruction, style)
        result["jobId"] = job_id
        return result
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(502, f"AI文案修改失败：{error}") from error


def _feedback_instruction(feedback: Any, style: str = "editorial") -> str:
    """把逐条修改意见拼成一句明确的指令，只列出用户真正填了的条目。"""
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


@app.post("/api/generate")
async def generate(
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
):
    suffix = Path(image.filename or "product.png").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(400, "请上传PNG、JPG或WEBP图片。")
    job_id = uuid.uuid4().hex[:12]
    job_dir = GENERATED_DIR / job_id
    job_dir.mkdir(parents=True)
    source = job_dir / f"source{suffix}"
    source.write_bytes(await image.read())
    try:
        resolved_title = (title or name or "新品上市").strip()
        resolved_subtitle = (subtitle or feature or "让美好融入日常").strip()
        try:
            parsed_points = json.loads(selling_points)
        except json.JSONDecodeError as error:
            raise ValueError("selling_points 必须是 JSON 数组。") from error
        if not isinstance(parsed_points, list):
            raise ValueError("selling_points 必须是 JSON 数组。")
        normalized_points = [str(point).strip()[:60] for point in parsed_points if str(point).strip()][:3]
        if not normalized_points:
            normalized_points = [point.strip() for point in (left_detail, right_detail) if point.strip()][:3]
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
        product = cutout(source, product_path)
        features = extract_product_features(product)
        mean = tuple(features["mean_rgb"])
        if style == "literary":
            literary_path = job_dir / "literary_zine.jpg"
            try:
                literary = generate_literary_zine(literary_path, copy_data, mean)
            except RuntimeError as error:
                raise HTTPException(503, str(error)) from error
            literary_url = _public(literary_path)
            product_name = str(copy_data.get("theme") or copy_data.get("name") or "文艺刊物海报")
            document = {
                "id": f"{job_id}_literary",
                "name": "文艺 · 极简刊物",
                "productName": product_name,
                "templateId": "literary-minimal-zine-v1",
                "backgroundProvider": "layered-literary-zine",
                "generationPrompt": literary["prompt"],
                "designRecipe": literary["recipe"],
                "qualityGate": literary["quality"],
                "canvas": {"width": 1080, "height": 1800, "backgroundColor": "#f1eadb"},
                "elements": literary_layered_elements(
                    literary_url, _public(product_path), product.size, literary["recipe"],
                ),
            }
            preview_path = job_dir / "literary_preview.jpg"
            _render(document).save(preview_path, quality=94)
            document["previewUrl"] = _public(preview_path)
            save_job({
                "job_id": job_id, "status": "complete", "style": style,
                "image_name": image.filename or "product.png", "product_features": features,
                "candidate_count": 1, "document": [document],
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
                _public(collage["paperPath"]), _public(collage["tornPath"]),
                _public(product_path), collage["productSize"], recipe,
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
                "canvas": {"width": 1080, "height": 1440, "backgroundColor": "#F4F0E6"},
                "elements": elements,
            }
            preview_path = job_dir / "collage_preview.jpg"
            _render(document).save(preview_path, quality=94)
            document["previewUrl"] = _public(preview_path)
            save_job({"job_id": job_id, "status": "complete", "style": style, "image_name": image.filename or "product.png", "product_features": features, "candidate_count": 1, "document": [document]})
            return {"jobId": job_id, "input": {"style": style, "copy": copy_data}, "productFeatures": features, "candidates": [document]}
        try:
            style_models = load_models_for(style)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        documents = []
        for index, style_model in enumerate(style_models):
            paper = str(style_model.get("style", {}).get("paper", "#faf5ed"))
            background_path = job_dir / f"learned_background_{index}.jpg"
            build_style_background(
                background_path, (retro_palette(mean) if style == "retro" else adaptive_palette(mean, paper)), product, style_model,
                style_key=style, variant_index=index,
            )
            document = create_document(
                job_id=job_id,
                product_url=_public(product_path),
                background_url=_public(background_path),
                product_size=product.size,
                mean_rgb=mean,
                copy=copy_data,
                style=style,
                model=style_model,
                variant_index=index,
                variant_count=len(style_models),
            )
            preview_path = job_dir / f"preview_learned_{index}.jpg"
            _render(document).save(preview_path, quality=94)
            document["previewUrl"] = _public(preview_path)
            documents.append(document)
        (job_dir / "documents.json").write_text(
            json.dumps(documents, ensure_ascii=False, indent=2), encoding="utf-8"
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


@app.post("/api/templates")
def save_poster_template(payload: dict[str, Any]):
    template = payload.get("template", payload)
    if not isinstance(template, dict):
        raise HTTPException(400, "template 必须是 JSON 对象。")
    try:
        return save_dynamic_template(
            template,
            DYNAMIC_TEMPLATE_DIR,
            template_id=str(payload.get("templateId") or template.get("templateId") or ""),
        )
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.get("/api/templates")
def dynamic_templates():
    return {"templates": list_dynamic_templates(DYNAMIC_TEMPLATE_DIR)}


@app.get("/api/templates/{template_id}")
def dynamic_template(template_id: str):
    try:
        return load_dynamic_template(template_id, DYNAMIC_TEMPLATE_DIR)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.put("/api/templates/{template_id}")
def update_poster_template(template_id: str, payload: dict[str, Any]):
    """Update an existing template: prompt, layers, bbox, zIndex, fields…"""
    template = payload.get("template", payload)
    if not isinstance(template, dict):
        raise HTTPException(400, "template 必须是 JSON 对象。")
    try:
        existing = load_dynamic_template(template_id, DYNAMIC_TEMPLATE_DIR)
        merged = {**existing, **template, "templateId": template_id}
        return save_dynamic_template(
            merged, DYNAMIC_TEMPLATE_DIR, template_id=template_id
        )
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.post("/api/templates/{template_id}/generate")
async def generate_from_dynamic_template(
    template_id: str,
    image: UploadFile = File(...),
    content_json: str = Form("{}", alias="content"),
):
    suffix = Path(image.filename or "product.png").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(400, "请上传 PNG、JPG 或 WEBP 商品图片。")
    try:
        template = load_dynamic_template(template_id, DYNAMIC_TEMPLATE_DIR)
        content = json.loads(content_json)
        if not isinstance(content, dict):
            raise ValueError("content 必须是 JSON 对象。")
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(400, str(error)) from error

    job_id = uuid.uuid4().hex[:12]
    job_dir = GENERATED_DIR / "template_jobs" / job_id
    job_dir.mkdir(parents=True)
    source = job_dir / f"source{suffix}"
    source.write_bytes(await image.read())
    try:
        product_path = job_dir / "product_cutout.png"
        product = cutout(source, product_path)
        product_visible_ratio = _visible_alpha_ratio(product)
        product_features = extract_product_features(product)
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
            document_id=f"template_{job_id}",
        )
        decoration_slots = []
        for layer_index, layer in enumerate(template.get("layers", []), start=1):
            if (
                layer.get("type") != "image"
                or layer.get("role") != "decoration"
            ):
                continue
            bbox = layer.get("bbox") or []
            if not isinstance(bbox, list) or len(bbox) != 4:
                continue
            decoration_slots.append({
                "slotId": str(layer.get("id") or f"decoration_{layer_index}"),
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
            slot["function"] = str(metadata.get("function", "装饰"))
            slot["kind"] = str(metadata.get("kind", "图形"))
        decoration_intents = [
            {
                "id": slot["slotId"],
                "function": str(
                    template_decorations.get(slot["slotId"], {}).get("function", "装饰")
                ),
                "kind": str(
                    template_decorations.get(slot["slotId"], {}).get("kind", "图形")
                ),
                "importance": slot.get("importance", "secondary"),
                "description": str(slot.get("description", "")),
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
                output_dir=GENERATED_DIR / "decorations" / "generated",
                public_prefix="/generated/decorations/generated",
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
async def generate_dynamic_template_copy(
    template_id: str,
    job_id: str = Form("", alias="jobId"),
    context: str = Form("{}"),
):
    try:
        template = load_dynamic_template(template_id, DYNAMIC_TEMPLATE_DIR)
        context_data = json.loads(context)
        if not isinstance(context_data, dict):
            raise ValueError("context 必须是 JSON 对象。")
        result = generate_template_copy(
            _job_product_path(job_id), template, context_data
        )
        result["jobId"] = job_id
        return result
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(400, str(error)) from error
    except Exception as error:
        raise HTTPException(502, f"动态模板文案生成失败：{error}") from error


@app.post("/api/templates/{template_id}/copy/refine")
def refine_dynamic_template_copy(template_id: str, payload: dict[str, Any]):
    try:
        template = load_dynamic_template(template_id, DYNAMIC_TEMPLATE_DIR)
        result = refine_template_copy(
            _job_product_path(str(payload.get("jobId", ""))),
            template,
            payload.get("current") if isinstance(payload.get("current"), dict) else {},
            payload.get("feedback") if isinstance(payload.get("feedback"), dict) else {},
        )
        result["jobId"] = str(payload.get("jobId", ""))
        return result
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except Exception as error:
        raise HTTPException(502, f"动态模板文案修改失败：{error}") from error


@app.post("/api/templates/analyze-reference")
async def analyze_reference_poster(image: UploadFile = File(...)):
    suffix = Path(image.filename or "poster.png").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(400, "请上传 PNG、JPG 或 WEBP 参考海报。")
    analysis_dir = GENERATED_DIR / "analysis"
    analysis_dir.mkdir(exist_ok=True)
    job_dir = analysis_dir / uuid.uuid4().hex[:12]
    job_dir.mkdir(parents=True)
    source = job_dir / f"source{suffix}"
    source.write_bytes(await image.read())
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
            document_id=str(payload.get("documentId", "poster_001")),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(400, f"模板实例化失败：{error}") from error


@app.post("/api/render")
def render_endpoint(document: dict[str, Any]):
    try:
        image = _render(document)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return Response(
            buffer.getvalue(), media_type="image/png",
            headers={"Content-Disposition": 'attachment; filename="poster.png"'},
        )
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
