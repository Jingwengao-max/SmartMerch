"""First-pass semantic analysis for a reference poster."""

from __future__ import annotations

import json
import math
import os
import re
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, ImageStat

from ai_copywriter import _data_url, _extract_json, configured as ai_configured
from color_utils import (
    color_distance,
    distinct_color_from_background,
    dominant_color,
    most_contrasting_color,
)
from layer_priority import LAYER_PRIORITY_VERSION, apply_layer_priority


ANALYSIS_PROMPT = """你是海报版式分析器。只返回一个 JSON 对象，不要返回 Markdown。

识别海报中的主要文字块和商品图片区域。坐标必须使用相对整张图片的归一化值，
并使用明确的 left/top/right/bottom 字段，所有值在 0 到 1 之间。

返回结构：
{
  "style": {
    "adjectives": ["形容词1", "形容词2", "形容词3", "形容词4", "形容词5"],
    "category": "极简/复古/科技/国潮/清新等",
    "palette": ["#rrggbb", "#rrggbb", "#rrggbb"],
    "tone": "视觉氛围"
  },
  "decorations": [
    {
      "id": "与下面 observations 中某个 decoration 层的 id 完全一致",
      "function": "点缀/装饰/后方衬托/强调/分割/氛围",
      "kind": "涂鸦/真实物品/几何图形/纹理/光效"
    }
  ],
  "background": {
    "color": "#rrggbb",
    "description": "背景的材质、明暗和氛围；不要再依赖原海报背景图"
  },
  "observations": [
    {
      "id": "文字使用 text_1，商品使用 product，装饰必须依次使用 decoration_1、decoration_2…",
      "type": "text 或 image",
      "roleCandidate": "title/subtitle/sellingPoint/price/slogan/footer/badge/product/logo/decoration/colorBlock/geometricPattern",
      "description": "装饰只写位置和功能，禁止写具体物品；其他图片元素可写视觉描述",
      "importance": "装饰元素的主次：primary 或 secondary；非装饰元素留空",
      "text": "文字内容，图片元素留空",
      "bbox": {
        "left": 0.0,
        "top": 0.0,
        "right": 1.0,
        "bottom": 1.0
      },
      "rotation": 0.0,
      "zIndex": 1,
      "opacity": 1.0,
      "style": {
        "fontCategory": "serif/sans/handwriting/display/calligraphy",
        "fontSize": 48,
        "fontWeight": 700,
        "color": "#rrggbb",
        "textAlign": "left/center/right",
        "writingMode": "horizontal/vertical",
        "fill": "仅 colorBlock 使用，原色块的 #rrggbb 颜色"
      },
      "confidence": 0.0
    }
  ]
}

要求：
1. 文字内容必须忠实识别，不要扩写。
2. 每个文字块只对应一个语义角色。
3. 商品主体标记为 product。
4. 无法判断的文字角色使用 unknown。
5. bbox 必须包住对应元素的可见区域，不能随意猜测。
6. background.color 必须给出最接近海报主背景的纯色，不要给商品或标题的主色。
7. style.fontSize 使用海报原始画布像素，例如 1080×1440 海报上的 96 就是 96px 字号。
8. style.adjectives 必须恰好 5 个，只用形容词，不能出现名词、具体物品或商品名。
9. decorations 只描述装饰的功能和类型，不能写具体物品名称；
   每个 id 必须对应 observations 中 roleCandidate=decoration 的层。
10. decoration 的 id 和描述都不能暗示原物品。禁止使用 star、mint、lemon、
    glass 等语义命名，例子只写“主标题上方的装饰物”“主物体右下角的点缀物”。
11. 必须检查每个文字、商品、Logo 和装饰是否倾斜。rotation 是元素自身矩形相对水平方向
    的旋转角，顺时针为正、逆时针为负，范围为 -180 到 180；水平元素返回 0。
    不能因为字段默认值是 0 就忽略明显倾斜。bbox 表示旋转前的元素自身矩形，宽度和高度
    使用该矩形的宽高；left/top/right/bottom 不是倾斜后外接矩形的四个极值。
12. 必须判断文字排版方向。普通横排返回 writingMode=horizontal；中文竖排、字从上到下
    且列从右到左返回 writingMode=vertical。竖排文字仍然按逻辑阅读顺序返回 text，
    不能为了视觉位置擅自打乱文字顺序。
13. 如果文字实际从左到右阅读，即使文本框偏高，也必须返回 horizontal；只有字形确实
    从上到下排列时才返回 vertical。不能仅根据 bbox 高宽比判断方向。
"""


def _normalize_bbox(value: Any) -> list[float] | None:
    if isinstance(value, dict):
        left = value.get("left", value.get("x"))
        top = value.get("top", value.get("y"))
        right = value.get("right")
        bottom = value.get("bottom")
        width = value.get("width", value.get("w"))
        height = value.get("height", value.get("h"))
        try:
            if right is not None and bottom is not None:
                x1, y1, x2, y2 = float(left), float(top), float(right), float(bottom)
            else:
                x1, y1 = float(left), float(top)
                x2, y2 = x1 + float(width), y1 + float(height)
        except (TypeError, ValueError):
            return None
    elif isinstance(value, list) and len(value) == 4:
        try:
            x1, y1, third, fourth = (float(item) for item in value)
        except (TypeError, ValueError):
            return None
        # Vision models frequently return [x1,y1,x2,y2] even when asked for
        # [x,y,width,height]. A sum beyond the canvas is a safe corner signal.
        if x1 + third > 1.000001 or y1 + fourth > 1.000001:
            x2, y2 = third, fourth
        else:
            x2, y2 = x1 + third, y1 + fourth
    else:
        return None
    x1 = min(1.0, max(0.0, x1))
    y1 = min(1.0, max(0.0, y1))
    x2 = min(1.0, max(0.0, x2))
    y2 = min(1.0, max(0.0, y2))
    left, right = min(x1, x2), max(x1, x2)
    top, bottom = min(y1, y2), max(y1, y2)
    if right - left <= 0 or bottom - top <= 0:
        return None
    return [
        round(left, 6),
        round(top, 6),
        round(right - left, 6),
        round(bottom - top, 6),
    ]


def _normalize_rotation(value: Any) -> float:
    try:
        rotation = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(rotation):
        return 0.0
    wrapped = ((rotation + 180) % 360 + 360) % 360 - 180
    return round(wrapped, 1)


def _edge_background_color(path: Path) -> str:
    """Estimate the poster background from its border instead of its content."""
    with Image.open(path) as opened:
        image = opened.convert("RGB")
        image.thumbnail((96, 96), Image.Resampling.LANCZOS)
    width, height = image.size
    pixels = image.load()
    border = []
    band = max(2, min(width, height) // 12)
    for y in range(height):
        for x in range(width):
            if x < band or x >= width - band or y < band or y >= height - band:
                border.append(pixels[x, y])
    if not border:
        return "#f5f5f5"

    # Quantization suppresses photographic noise while preserving the actual
    # background hue instead of falling back to the global average.
    buckets = Counter(
        (red // 16, green // 16, blue // 16)
        for red, green, blue in border
    )
    bucket, _ = buckets.most_common(1)[0]
    matching = [
        pixel for pixel in border
        if (pixel[0] // 16, pixel[1] // 16, pixel[2] // 16) == bucket
    ]
    red = round(sum(pixel[0] for pixel in matching) / len(matching))
    green = round(sum(pixel[1] for pixel in matching) / len(matching))
    blue = round(sum(pixel[2] for pixel in matching) / len(matching))
    return f"#{red:02x}{green:02x}{blue:02x}"


def _bbox_average_color(path: Path, bbox: list[float]) -> str:
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
        return dominant_color(image, bbox)


def _font_id(value: Any) -> str:
    category = str(value or "").strip().lower()
    if any(token in category for token in ("serif", "song", "宋")):
        return "serif"
    if any(token in category for token in ("sans", "hei", "黑")):
        return "sans"
    if any(token in category for token in ("hand", "手写", "文楷")):
        return "hand"
    if any(token in category for token in ("brush", "calligraphy", "书法", "毛笔")):
        return "brush"
    if any(token in category for token in ("display", "装饰", "标题")):
        return "xiaowei"
    return "sans"


def _infer_writing_mode(
    item: dict[str, Any],
    bbox: list[float],
    font_size: int,
    canvas_height: int,
    canvas_width: int | None,
) -> str:
    text = re.sub(r"\s+", "", str(item.get("text", "")).strip())
    if not text:
        return "vertical" if bbox[3] > bbox[2] * 1.6 else "horizontal"
    width = max(1, canvas_width or round(canvas_height * 0.75))
    box_width = bbox[2] * width
    box_height = bbox[3] * canvas_height
    glyph = max(8, font_size)
    per_line = max(1, int(box_width // glyph))
    per_column = max(1, int(box_height // glyph))
    horizontal_lines = math.ceil(len(text) / per_line)
    vertical_columns = math.ceil(len(text) / per_column)
    horizontal_fits = horizontal_lines * glyph * 1.18 <= box_height
    vertical_fits = vertical_columns * glyph * 1.18 <= box_width
    if horizontal_fits:
        return "horizontal"
    if vertical_fits:
        return "vertical"
    return "vertical" if bbox[3] > bbox[2] * 1.6 else "horizontal"


def _normalize_text_style(
    item: dict[str, Any],
    bbox: list[float],
    height: int,
    width: int | None = None,
) -> dict[str, Any]:
    style = item.get("style") if isinstance(item.get("style"), dict) else {}
    try:
        estimated_size = max(18, round(bbox[3] * height * 0.58))
    except (TypeError, ValueError):
        estimated_size = 40
    try:
        font_size = max(8, min(2000, int(style.get("fontSize", estimated_size))))
    except (TypeError, ValueError):
        font_size = estimated_size
    try:
        font_weight = max(100, min(900, int(style.get("fontWeight", 700))))
    except (TypeError, ValueError):
        font_weight = 700
    color = str(style.get("color", "#222222"))
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        color = "#222222"
    align = str(style.get("textAlign", style.get("align", "left"))).lower()
    if align not in {"left", "center", "right"}:
        align = "left"
    writing_mode = str(
        style.get("writingMode", item.get("writingMode", ""))
    ).strip().lower()
    writing_mode_source = "vision"
    if writing_mode not in {"horizontal", "vertical"}:
        writing_mode_source = "inferred"
        writing_mode = _infer_writing_mode(item, bbox, font_size, height, width)
    return {
        "fontId": _font_id(style.get("fontCategory", style.get("fontId"))),
        "fontSize": font_size,
        "referenceFontSize": font_size,
        "fontSizeSource": "vision" if style.get("fontSize") is not None else "estimated-from-bbox",
        "preserveReferenceFontSize": True,
        "fontWeight": font_weight,
        "color": color,
        "textAlign": align,
        "writingMode": writing_mode,
        "writingModeSource": writing_mode_source,
        "lineHeight": max(font_size, int(style.get("lineHeight", round(font_size * 1.18)))),
        "letterSpacing": float(style.get("letterSpacing", 0) or 0),
    }


def _palette(path: Path) -> list[str]:
    with Image.open(path) as opened:
        image = opened.convert("RGB")
        image.thumbnail((160, 160))
        quantized = image.quantize(colors=5)
        palette = quantized.getpalette() or []
        counts = quantized.getcolors() or []
    colors: list[str] = []
    for _, index in sorted(counts, reverse=True):
        offset = index * 3
        rgb = tuple(palette[offset:offset + 3])
        if len(rgb) == 3:
            colors.append("#" + "".join(f"{value:02x}" for value in rgb))
    return colors[:3]


def _prepare_vision_image(path: Path, max_edge: int = 1280) -> tuple[Path, tuple[int, int]]:
    """Create a smaller JPEG copy for vision inference while preserving aspect ratio."""
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGBA")
        image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        flattened = Image.new("RGB", image.size, "#ffffff")
        flattened.paste(image, mask=image.getchannel("A"))
    target = path.with_name(f".vision-{uuid.uuid4().hex[:10]}.jpg")
    flattened.save(target, format="JPEG", quality=85, optimize=True)
    return target, flattened.size


def _call_vision(path: Path) -> dict[str, Any]:
    import requests

    endpoint = os.environ["AI_API_URL"].strip().rstrip("/")
    if endpoint.endswith("/v1"):
        endpoint += "/chat/completions"
    elif not endpoint.endswith("/chat/completions"):
        endpoint += "/chat/completions"
    payload = {
        "model": os.getenv("AI_MODEL", "qwen3-vl-plus").strip(),
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": ANALYSIS_PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text": "分析这张参考海报并返回结构化 JSON。"},
                {"type": "image_url", "image_url": {"url": _data_url(path)}},
            ]},
        ],
    }
    headers = {
        "Authorization": f"Bearer {os.environ['AI_API_KEY'].strip()}",
        "Content-Type": "application/json",
    }
    response = requests.post(endpoint, headers=headers, json=payload, timeout=120)
    if response.status_code == 400:
        payload.pop("response_format", None)
        response = requests.post(endpoint, headers=headers, json=payload, timeout=120)
    if not response.ok:
        raise RuntimeError(
            f"视觉模型接口返回 HTTP {response.status_code}：{response.text[:800]}"
        )
    content = response.json()["choices"][0]["message"]["content"]
    if isinstance(content, list):
        content = "".join(
            str(item.get("text", "")) for item in content if isinstance(item, dict)
        )
    return _extract_json(content)


def analyze_reference(path: Path) -> dict[str, Any]:
    if not ai_configured():
        raise RuntimeError("尚未配置视觉模型，暂时无法自动解析参考海报。")
    with Image.open(path) as opened:
        image = opened.convert("RGB")
        width, height = image.size
        average = tuple(round(value) for value in ImageStat.Stat(image).mean)
    max_edge = max(640, int(os.getenv("VISION_MAX_EDGE", "1280")))
    vision_path, vision_size = _prepare_vision_image(path, max_edge)
    try:
        raw = _call_vision(vision_path)
    finally:
        vision_path.unlink(missing_ok=True)
    style = raw.get("style") if isinstance(raw.get("style"), dict) else {}
    raw_background = raw.get("background") if isinstance(raw.get("background"), dict) else {}
    palette = [str(color) for color in style.get("palette", []) if re.fullmatch(
        r"#[0-9a-fA-F]{6}", str(color)
    )][:5]
    if not palette:
        palette = _palette(path)
    background_color = str(raw_background.get("color", "")).strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", background_color):
        background_color = _edge_background_color(path)
    product_bbox = None
    for item in raw.get("observations", []):
        if not isinstance(item, dict):
            continue
        role = str(
            item.get("roleCandidate") or item.get("role") or ""
        ).strip().lower()
        if role == "product":
            product_bbox = _normalize_bbox(item.get("bbox"))
            if product_bbox is not None:
                break
    if product_bbox is not None:
        with Image.open(path) as opened:
            product_color = dominant_color(
                ImageOps.exif_transpose(opened).convert("RGB"),
                product_bbox,
            )
    else:
        product_color = most_contrasting_color(palette, background_color)
    product_color = (
        distinct_color_from_background(product_color, background_color)
        if product_color
        else ""
    )
    observations = []
    raw_decoration_meta = {
        str(item.get("id", "")).strip(): item
        for item in raw.get("decorations", [])
        if isinstance(item, dict) and str(item.get("id", "")).strip()
    }
    decoration_records = []
    decoration_counter = 0
    used_ids: set[str] = set()
    for index, item in enumerate(raw.get("observations", [])):
        if not isinstance(item, dict):
            continue
        bbox = _normalize_bbox(item.get("bbox"))
        if bbox is None:
            continue
        element_type = str(item.get("type", "text"))
        if element_type not in {"text", "image", "shape"}:
            element_type = "text"
        raw_id = str(item.get("id") or f"{element_type}_{index + 1}")
        role_candidate = str(item.get("roleCandidate", "unknown"))
        if role_candidate == "decoration":
            decoration_counter += 1
            public_id = f"decoration_{decoration_counter}"
            while public_id in used_ids:
                decoration_counter += 1
                public_id = f"decoration_{decoration_counter}"
            decoration_records.append((public_id, raw_id))
        else:
            public_id = raw_id
            while public_id in used_ids:
                public_id = f"{raw_id}_{index + 1}"
        used_ids.add(public_id)
        style = _normalize_text_style(
            item,
            bbox,
            height,
            width,
        ) if element_type == "text" else {}
        rotation = _normalize_rotation(item.get("rotation", 0))
        try:
            z_index = int(item.get("zIndex", index + 1) or index + 1)
        except (TypeError, ValueError):
            z_index = index + 1
        try:
            opacity = max(0.0, min(1.0, float(item.get("opacity", 1))))
        except (TypeError, ValueError):
            opacity = 1.0
        raw_fill = str(
            item.get("fill") or style.get("fill") or ""
        ).strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", raw_fill):
            raw_fill = ""
        if raw_fill and color_distance(raw_fill, background_color) < 28:
            raw_fill = ""
        fallback_fill = product_color or distinct_color_from_background(
            _bbox_average_color(path, bbox),
            background_color,
        )
        observations.append({
            "id": public_id,
            "type": element_type,
            "roleCandidate": role_candidate,
            "description": (
                ""
                if role_candidate == "decoration"
                else str(item.get("description", "")).strip()[:240]
            ),
            "importance": (
                "primary"
                if str(item.get("importance", "")).lower() == "primary"
                else "secondary"
            ) if role_candidate == "decoration" else "",
            "text": str(item.get("text", "")).strip(),
            "bbox": bbox,
            "rotation": rotation,
            "zIndex": z_index,
            "opacity": opacity,
            "style": style,
            "fill": raw_fill or fallback_fill
            if role_candidate == "colorBlock"
            else "",
            "confidence": max(
                0.0, min(1.0, float(item.get("confidence", 0.5) or 0.5))
            ),
            "reviewRequired": float(item.get("confidence", 0.5) or 0.5) < 0.75,
        })

    apply_layer_priority(observations)
    adjectives = [
        str(value).strip()[:20]
        for value in style.get("adjectives", [])
        if str(value).strip()
    ][:5]
    decorations = []
    for public_id, raw_id in decoration_records:
        meta = raw_decoration_meta.get(raw_id, {})
        decorations.append({
            "id": public_id,
            "function": str(meta.get("function", "装饰")).strip()[:40] or "装饰",
            "kind": str(meta.get("kind", "装饰")).strip()[:40] or "装饰",
        })

    return {
        "schemaVersion": 1,
        "analysisId": uuid.uuid4().hex[:12],
        "imageId": path.parent.name,
        "canvas": {"width": width, "height": height},
        "style": {
            "adjectives": adjectives,
            "category": str(style.get("category", "待确认")),
            "palette": palette,
            "tone": str(style.get("tone", "待确认")),
            "average": average,
            "productColor": product_color,
        },
        "analysisMeta": {
            "sourceSize": [width, height],
            "visionSize": list(vision_size),
            "visionMaxEdge": max_edge,
            "layerPriorityVersion": LAYER_PRIORITY_VERSION,
            "layerOrderCustomized": False,
        },
        "decorations": decorations,
        "background": {
            "mode": "solid",
            "color": background_color,
            "description": str(raw_background.get("description", "")).strip()[:300],
        },
        "observations": observations,
    }
