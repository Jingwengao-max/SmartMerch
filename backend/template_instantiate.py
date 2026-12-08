"""Instantiate a reusable template with new content."""

from __future__ import annotations

import math
from copy import deepcopy
from typing import Any

from PIL import Image, ImageDraw

from layout_engine import load_font
from text_box import fit_text_to_box
from title_font_selector import (
    TITLE_ROLES,
    choose_body_font,
    choose_title_font_group,
    score_title_font,
)


def _pixel_bbox(bbox: list[float], canvas: dict[str, Any]) -> tuple[int, int, int, int]:
    width = float(canvas["width"])
    height = float(canvas["height"])
    return (
        round(float(bbox[0]) * width),
        round(float(bbox[1]) * height),
        max(1, round(float(bbox[2]) * width)),
        max(1, round(float(bbox[3]) * height)),
    )


def _fit_image(bbox: tuple[int, int, int, int],
               source_size: tuple[int, int] | None) -> tuple[int, int, int, int]:
    if not source_size:
        return bbox
    x, y, width, height = bbox
    source_ratio = source_size[0] / max(1, source_size[1])
    target_ratio = width / max(1, height)
    if source_ratio > target_ratio:
        render_width, render_height = width, round(width / source_ratio)
    else:
        render_height, render_width = height, round(height * source_ratio)
    return (
        x + (width - render_width) // 2,
        y + (height - render_height) // 2,
        render_width,
        render_height,
    )


def _fit_product(bbox: tuple[int, int, int, int],
                 source_size: tuple[int, int] | None,
                 canvas_size: tuple[int, int],
                 visible_ratio: float = 1.0
                 ) -> tuple[tuple[int, int, int, int], str]:
    """Contain first; recover area when a different aspect makes it tiny."""
    if not source_size:
        return bbox, "strict"
    x, y, width, height = bbox
    canvas_width, canvas_height = canvas_size
    source_width, source_height = source_size
    if source_width <= 0 or source_height <= 0:
        return bbox, "strict"
    source_ratio = source_width / source_height
    box_ratio = width / max(1, height)
    if source_ratio > box_ratio:
        strict_width, strict_height = width, max(1, round(width / source_ratio))
    else:
        strict_height, strict_width = height, max(1, round(height * source_ratio))
    ratio = max(0.02, min(1.0, float(visible_ratio)))
    box_area = float(width * height)
    strict_visible_area = strict_width * strict_height * ratio
    if strict_visible_area >= box_area * (2 / 3):
        return (
            (
                x + (width - strict_width) // 2,
                y + (height - strict_height) // 2,
                strict_width,
                strict_height,
            ),
            "strict",
        )

    # Preserve the product aspect ratio while targeting the reference box's
    # visible area. The 0.999 factor prevents integer rounding from exceeding it.
    scale = math.sqrt(
        box_area / max(1.0, source_width * source_height * ratio)
    ) * 0.999
    render_width = max(1, math.floor(source_width * scale))
    render_height = max(1, math.floor(source_height * scale))
    if render_width > canvas_width or render_height > canvas_height:
        canvas_scale = min(
            canvas_width / render_width,
            canvas_height / render_height,
        )
        render_width = max(1, math.floor(render_width * canvas_scale))
        render_height = max(1, math.floor(render_height * canvas_scale))
    render_x = x + (width - render_width) // 2
    render_x = max(0, min(canvas_width - render_width, render_x))
    render_y = y + height - render_height
    render_y = max(0, min(canvas_height - render_height, render_y))
    return (render_x, render_y, render_width, render_height), "area-adapted"


def _content_value(content: dict[str, Any], key: str | None,
                   fallback: Any = "") -> str:
    if not key:
        return str(fallback or "")
    value = content.get(key, fallback)
    if isinstance(value, list):
        return "\n".join(str(item) for item in value if str(item).strip())
    return str(value or "")


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: Any,
                letter_spacing: float) -> float:
    return (
        draw.textlength(text, font=font)
        + letter_spacing * max(0, len(text) - 1)
    )


def _wrap_text(text: str, draw: ImageDraw.ImageDraw, font: Any,
               max_width: int, letter_spacing: float) -> list[str]:
    lines = []
    for paragraph in text.splitlines() or [""]:
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for character in paragraph:
            candidate = current + character
            if current and _text_width(
                draw, candidate, font, letter_spacing
            ) > max_width:
                lines.append(current.rstrip())
                current = character.lstrip()
            else:
                current = candidate
        lines.append(current.rstrip())
    return lines


def _fit_reference_text(content: str, bbox: tuple[int, int, int, int],
                        style: dict[str, Any], max_lines: int
                        ) -> tuple[str, int, int, float]:
    """Keep the analyzed font size and shrink only when the new copy cannot fit."""
    _, _, width, height = bbox
    reference_size = max(
        8,
        int(style.get("referenceFontSize", style.get("fontSize", 40))),
    )
    weight = int(style.get("fontWeight", 400))
    family = style.get("fontId", "sans")
    reference_line_height = max(
        reference_size,
        int(style.get("lineHeight", round(reference_size * 1.18))),
    )
    reference_spacing = float(style.get("letterSpacing", 0))
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    explicit_lines = max(1, len(content.splitlines()))
    allowed_lines = max(explicit_lines, max(1, int(max_lines)))
    if style.get("preserveReferenceFontSize", True):
        font = load_font(reference_size, weight, family)
        lines = _wrap_text(content, draw, font, width, reference_spacing)
        return (
            "\n".join(lines),
            reference_size,
            reference_line_height,
            reference_spacing,
        )
    best: tuple[str, int, int, float] | None = None
    low, high = 8, reference_size
    while low <= high:
        size = (low + high) // 2
        font = load_font(size, weight, family)
        line_height = max(
            8,
            round(reference_line_height * size / reference_size),
        )
        spacing = reference_spacing * size / reference_size
        lines = _wrap_text(content, draw, font, width, spacing)
        glyph_box = draw.textbbox((0, 0), "国Ag", font=font)
        glyph_height = max(1, glyph_box[3] - glyph_box[1])
        total_height = (len(lines) - 1) * line_height + glyph_height
        widest = max(
            (_text_width(draw, line, font, spacing) for line in lines),
            default=0,
        )
        if (
            len(lines) <= allowed_lines
            and widest <= width
            and total_height <= height
        ):
            best = ("\n".join(lines), size, line_height, spacing)
            low = size + 1
        else:
            high = size - 1
    if best:
        return best
    size = 8
    font = load_font(size, weight, family)
    spacing = reference_spacing * size / reference_size
    selected_lines = _wrap_text(content, draw, font, width, spacing)
    line_height = max(
        8,
        round(reference_line_height * size / reference_size),
    )
    return (
        "\n".join(selected_lines),
        size,
        line_height,
        spacing,
    )


def _select_title_font(content: str, bbox: tuple[int, int, int, int],
                       style: dict[str, Any], max_lines: int,
                       product_name: str
                       ) -> tuple[str, str, int, int, float, dict[str, Any]]:
    reference_font = str(style.get("fontId", "sans"))
    group, candidates, group_scores = choose_title_font_group(
        style,
        product_name,
        reference_font,
    )
    evaluated = []
    best: tuple[str, str, int, int, float] | None = None
    best_score = -1.0
    reference_size = max(
        1,
        int(style.get("referenceFontSize", style.get("fontSize", 40))),
    )
    for index, font_id in enumerate(candidates):
        trial_style = {**style, "fontId": font_id}
        fitted = _fit_reference_text(
            content, bbox, trial_style, max_lines
        )
        effective_size = fitted[1]
        style_result = score_title_font(
            font_id,
            style,
            product_name,
        )
        fit_ratio = min(1.0, effective_size / reference_size)
        # Typography style determines the ranking. Effective size only breaks
        # near-ties after the font can fit inside the title frame.
        score = style_result["styleScore"] * 100 + fit_ratio
        evaluated.append({
            "fontId": font_id,
            "effectiveFontSize": effective_size,
            "lineCount": len(fitted[0].splitlines()),
            "score": round(score, 3),
            "styleScore": style_result["styleScore"],
            "fitRatio": round(fit_ratio, 6),
            "matchedTraits": style_result["matchedTraits"],
        })
        if best is None or score > best_score:
            best = (font_id, *fitted)
            best_score = score
    if best is None:
        fitted = _fit_reference_text(content, bbox, style, max_lines)
        return reference_font, *fitted, {
            "mode": "fallback",
            "group": "minimal",
            "candidates": [],
            "evaluated": [],
        }
    font_id, fitted_content, size, line_height, spacing = best
    return font_id, fitted_content, size, line_height, spacing, {
        "mode": "auto",
        "group": group,
        "referenceFontId": reference_font,
        "candidates": candidates,
        "evaluated": evaluated,
        "groups": group_scores,
    }


def instantiate_template(template: dict[str, Any], content: dict[str, Any], *,
                         product_url: str, background_url: str = "",
                         product_size: tuple[int, int] | None = None,
                         product_visible_ratio: float = 1.0,
                         document_id: str = "poster_001") -> dict[str, Any]:
    """Build a PosterDocument consumable by the existing editor and renderer."""
    canvas = deepcopy(template["canvas"])
    if background_url:
        canvas["backgroundImage"] = background_url
    else:
        background = template.get("background") or {}
        palette = (template.get("style") or {}).get("palette") or []
        canvas["backgroundColor"] = (
            background.get("color")
            or (palette[0] if palette else "#f5f5f5")
        )

    elements: list[dict[str, Any]] = []
    product_name = str(
        content.get("title")
        or content.get("subtitle")
        or content.get("productName")
        or ""
    )
    fields = {
        str(field.get("key")): field
        for field in template.get("fields", [])
        if isinstance(field, dict) and field.get("key")
    }
    reference_body_font = next(
        (
            str((layer.get("style") or {}).get("fontId", ""))
            for layer in template.get("layers", [])
            if layer.get("type") == "text"
            and layer.get("role") not in TITLE_ROLES
            and (layer.get("style") or {}).get("fontId")
        ),
        "",
    )
    body_font_decision = choose_body_font(
        template.get("style") or {},
        product_name,
        reference_body_font,
    )
    body_font = str(body_font_decision["fontId"])
    for layer in template.get("layers", []):
        x, y, width, height = _pixel_bbox(layer["bbox"], canvas)
        element = {
            "id": layer["id"],
            "type": layer["type"],
            "role": layer.get("role"),
            "x": x,
            "y": y,
            "width": width,
            "height": height,
            "rotation": float(layer.get("rotation", 0)),
            "zIndex": int(layer.get("zIndex", 1)),
            "opacity": float(layer.get("opacity", 1)),
        }
        if layer["type"] == "text":
            style = deepcopy(layer.get("style") or {})
            is_title = layer.get("role") in TITLE_ROLES
            raw_content = _content_value(
                content, layer.get("bindTo"), ""
            )
            if not raw_content.strip():
                continue
            field = fields.get(str(layer.get("bindTo") or ""), {})
            max_lines = int(field.get("maxLines", 3))
            font_selection = None
            if (
                is_title
                and str(style.get("fontSelection", "")) != "manual"
            ):
                (
                    chosen_font,
                    fitted_content,
                    fitted_size,
                    fitted_line_height,
                    fitted_spacing,
                    font_selection,
                ) = _select_title_font(
                    raw_content,
                    (x, y, width, height),
                    style,
                    max_lines,
                    product_name,
                )
                font_scope = "title"
            else:
                chosen_font = (
                    str(style.get("fontId", body_font))
                    if is_title
                    else body_font
                )
                fitted_content, fitted_size, fitted_line_height, fitted_spacing = (
                    _fit_reference_text(
                        raw_content,
                        (x, y, width, height),
                        {**style, "fontId": chosen_font},
                        max_lines,
                    )
                )
                font_scope = "title" if is_title else "body"
            element.update({
                "content": fitted_content,
                "fontSize": fitted_size,
                "referenceFontSize": int(
                    style.get("referenceFontSize", style.get("fontSize", 40))
                ),
                "fontSizeSource": style.get("fontSizeSource", "template"),
                "preserveReferenceFontSize": bool(
                    style.get("preserveReferenceFontSize", True)
                ),
                "fontWeight": int(style.get("fontWeight", 400)),
                "fontFamily": chosen_font,
                "color": style.get("color", "#222222"),
                "textAlign": style.get("textAlign", "left"),
                "writingMode": style.get("writingMode", "horizontal"),
                "verticalAlign": style.get("verticalAlign", "top"),
                "lineHeight": fitted_line_height,
                "letterSpacing": fitted_spacing,
                "fontScope": font_scope,
            })
            if font_selection is not None:
                element["fontSelection"] = font_selection
        elif layer["type"] == "image":
            if layer.get("bindTo") == "product":
                src = product_url
                product_rect, product_layout = _fit_product(
                    (x, y, width, height),
                    product_size,
                    (int(canvas["width"]), int(canvas["height"])),
                    product_visible_ratio,
                )
                element.update(_coordinates(product_rect))
                element["productLayout"] = product_layout
            elif layer.get("role") == "decoration":
                # Never reuse pixels from the reference template. Decoration
                # slots are generated after text and product instantiation.
                continue
            else:
                src = str(layer.get("assetId") or layer.get("src") or "")
                if not src.startswith((
                    "/generated/",
                    "/decorations/",
                    "/poster-design-static/",
                )):
                    # P0 keeps unsupported decoration regions in the flattened
                    # background. Rendering an empty placeholder would fail the
                    # local-asset guard.
                    continue
            element["src"] = src
            element["blur"] = int(layer.get("blur", 0))
            element["flipX"] = bool(layer.get("flipX", False))
            element["flipY"] = bool(layer.get("flipY", False))
        elif layer["type"] == "shape":
            element.update(deepcopy(layer.get("style") or {}))
            element.setdefault("shape", "rect")
            element.setdefault("fill", "#ffffff")
        else:
            continue
        elements.append(element)

    for element in elements:
        if element.get("type") == "text":
            fit_text_to_box(element)

    return {
        "id": document_id,
        "name": str(template.get("name", "模板海报")),
        "productName": product_name,
        "templateId": str(template.get("templateId", "template_001")),
        "backgroundProvider": "template-instantiator",
        "palette": deepcopy(template.get("style", {}).get("palette", [])),
        "typography": {
            "bodyFont": body_font_decision,
            "rule": "除标题外所有文字使用同一正文字体",
        },
        "canvas": canvas,
        "elements": elements,
    }


def _coordinates(rect: tuple[int, int, int, int]) -> dict[str, int]:
    return {
        "x": rect[0],
        "y": rect[1],
        "width": rect[2],
        "height": rect[3],
    }
