"""Render cached, content-neutral thumbnails for dynamic templates."""

from __future__ import annotations

import re
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from background_texture import build_textured_background
from color_utils import color_distance, distinct_color_from_background
from template_compiler import GENERATED_IMAGE_ROLES
from template_instantiate import instantiate_template
from title_font_selector import TITLE_ROLES


_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_PREVIEW_BACKGROUND_URL = "__smartmerch_template_preview_background__"
_PREVIEW_PRODUCT_URL = "__smartmerch_template_preview_product__"

_ROLE_PLACEHOLDERS = {
    "title": "主标题",
    "heroTitle": "主标题",
    "subtitle": "商品名",
    "productName": "商品名",
    "sellingPoint": "核心卖点",
    "slogan": "品牌口号",
    "badge": "新品",
    "price": "¥ 99",
    "footer": "底部说明",
    "logo": "品牌",
    "intro": "商品介绍",
    "year": "2026",
}


def _valid_hex(value: Any, fallback: str) -> str:
    color = str(value or "").strip()
    return color if _HEX_COLOR.fullmatch(color) else fallback


def _rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))


def _shade(color: str, factor: float) -> str:
    red, green, blue = _rgb(color)
    return "#" + "".join(
        f"{max(0, min(255, round(channel * factor))):02x}"
        for channel in (red, green, blue)
    )


def _placeholder_content(template: dict[str, Any]) -> dict[str, Any]:
    """Give every text field short copy that exposes its frame and hierarchy."""
    bindings = {
        str(layer.get("bindTo")): str(layer.get("role") or "")
        for layer in template.get("layers", [])
        if isinstance(layer, dict) and layer.get("bindTo")
    }
    content: dict[str, Any] = {}
    for field in template.get("fields", []):
        if not isinstance(field, dict) or field.get("type") == "image":
            continue
        key = str(field.get("key") or "").strip()
        if not key:
            continue
        role = bindings.get(key, "")
        role_key = role.split("_", 1)[0]
        label = str(field.get("label") or "").strip()
        placeholder = _ROLE_PLACEHOLDERS.get(role_key)
        if not placeholder:
            placeholder = label if label and label not in {"文本", "Text"} else "示例文字"
        if field.get("type") == "list":
            count = max(1, int(field.get("maxItems") or 1))
            content[key] = [placeholder for _ in range(count)]
        else:
            content[key] = placeholder
    return content


def _placeholder_product(color: str) -> Image.Image:
    """Draw a neutral product silhouette used only inside template previews."""
    image = Image.new("RGBA", (480, 560), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    red, green, blue = _rgb(color)
    outline = _rgb(_shade(color, 0.78))
    draw.rounded_rectangle(
        (116, 132, 364, 536),
        radius=76,
        fill=(red, green, blue, 226),
        outline=(*outline, 245),
        width=5,
    )
    draw.rounded_rectangle(
        (172, 58, 308, 164),
        radius=28,
        fill=(*outline, 245),
    )
    draw.rounded_rectangle(
        (154, 218, 196, 250),
        radius=14,
        fill=(255, 255, 255, 58),
    )
    return image


def _accent_color(template: dict[str, Any], background_color: str) -> str:
    background = template.get("background") or {}
    palette = (template.get("style") or {}).get("palette")
    candidates = palette if isinstance(palette, list) else []
    preferred = str((template.get("style") or {}).get("productColor") or "")
    candidates = [preferred, *candidates]
    for item in candidates:
        color = str(item or "").strip()
        if _HEX_COLOR.fullmatch(color) and color_distance(color, background_color) >= 24:
            return color
    return distinct_color_from_background("#b8aa98", background_color)


def _add_slot_placeholders(
    document: dict[str, Any],
    template: dict[str, Any],
    *,
    accent: str,
) -> None:
    """Keep generated decoration areas legible without inventing artwork."""
    elements = document.get("elements")
    if not isinstance(elements, list):
        return
    existing = {str(element.get("id")) for element in elements}
    canvas = document.get("canvas") or {}
    width = int(canvas.get("width") or 0)
    height = int(canvas.get("height") or 0)
    for layer in template.get("layers", []):
        if (
            not isinstance(layer, dict)
            or layer.get("type") != "image"
            or layer.get("role") not in GENERATED_IMAGE_ROLES
            or str(layer.get("id") or "") in existing
        ):
            continue
        bbox = layer.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4:
            continue
        layer_id = str(layer.get("id") or "decoration")
        layer_width = max(1, round(float(bbox[2]) * width))
        layer_height = max(1, round(float(bbox[3]) * height))
        opacity = max(0.0, min(1.0, float(layer.get("opacity", 1))))
        elements.append({
            "id": f"{layer_id}__preview_slot",
            "type": "shape",
            "role": layer.get("role"),
            "x": round(float(bbox[0]) * width),
            "y": round(float(bbox[1]) * height),
            "width": layer_width,
            "height": layer_height,
            "rotation": float(layer.get("rotation", 0)),
            "zIndex": int(layer.get("zIndex", 1)),
            "opacity": round(max(0.08, min(0.2, opacity * 0.17)), 3),
            "shape": "rect",
            "fill": accent,
            "radius": max(6, round(min(layer_width, layer_height) * 0.16)),
        })


def render_template_preview(
    template: dict[str, Any],
    renderer: Any,
    *,
    max_width: int = 360,
    max_height: int = 480,
) -> Image.Image:
    """Return a small JPEG-ready preview built from the reusable template."""
    canvas = template.get("canvas") or {}
    width = int(canvas.get("width") or 0)
    height = int(canvas.get("height") or 0)
    if not 1 <= width <= 4096 or not 1 <= height <= 4096:
        raise ValueError("模板画布尺寸无效，无法生成预览图。")
    profile = template.get("style") or {}
    background = template.get("background") or {}
    palette = profile.get("palette")
    fallback_color = (
        str(palette[0])
        if isinstance(palette, list) and palette
        else "#f5f5f5"
    )
    background_color = _valid_hex(background.get("color"), _valid_hex(fallback_color, "#f5f5f5"))
    product_color = _valid_hex(profile.get("productColor"), "#b5a492")
    accent = _accent_color(template, background_color)
    content = _placeholder_content(template)
    product_placeholder = _placeholder_product(product_color)
    preview_template = deepcopy(template)
    for layer in preview_template.get("layers", []):
        if (
            isinstance(layer, dict)
            and layer.get("type") == "text"
            and layer.get("role") in TITLE_ROLES
        ):
            layer.setdefault("style", {})["fontSelection"] = "manual"

    with tempfile.TemporaryDirectory(prefix="smartmerch-template-preview-") as temporary:
        directory = Path(temporary)
        background_path = directory / "background.png"
        product_path = directory / "product.png"
        build_textured_background(
            (width, height),
            background_color,
            texture=background.get("texture", "none"),
            intensity=background.get("textureIntensity", 0.12),
            scale=background.get("textureScale", 1.0),
            token=template.get("templateId", "template-preview"),
        ).save(background_path)
        product_placeholder.save(product_path)

        def resolve_preview_asset(asset_url: str, **kwargs: Any) -> Path:
            if asset_url == _PREVIEW_BACKGROUND_URL:
                return background_path
            if asset_url == _PREVIEW_PRODUCT_URL:
                return product_path
            return renderer.asset_path(asset_url, works_root=kwargs.get("works_root"))

        document = instantiate_template(
            preview_template,
            content,
            product_url=_PREVIEW_PRODUCT_URL,
            background_url=_PREVIEW_BACKGROUND_URL,
            product_size=product_placeholder.size,
            product_visible_ratio=0.86,
            product_color=product_color,
            document_id=f"template_preview_{template.get('templateId', 'template')}",
        )
        _add_slot_placeholders(document, template, accent=accent)
        preview = renderer.render(document, asset_resolver=resolve_preview_asset).convert("RGB")

    preview.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
    return preview
