"""Render editable poster documents into raster previews."""

from __future__ import annotations

import math
from pathlib import Path
from collections.abc import Callable
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from layout_engine import load_font
from text_layout import measure_text_layout, measure_vertical_text_layout

_MAX_EDGE = 4096
_MAX_IMAGE_PIXELS = 12_000_000
_MAX_DOCUMENT_PIXELS = 96_000_000
_MAX_LAYERS = 256
_MAX_FONT_SIZE = 1024


def _checked_pixels(width: int, height: int) -> int:
    pixels = width * height
    if not (1 <= width <= _MAX_EDGE and 1 <= height <= _MAX_EDGE) or pixels > _MAX_IMAGE_PIXELS:
        raise ValueError("画布或图层尺寸超出渲染限制。")
    return pixels


def _layer_dimensions(element: dict[str, Any]) -> tuple[int, int]:
    return (
        max(1, round(float(element["width"]))),
        max(1, round(float(element["height"]))),
    )


def _validate_render_dimensions(
    size: tuple[int, int], elements: list[dict[str, Any]],
) -> None:
    pixels = _checked_pixels(*size)
    if len(elements) > _MAX_LAYERS:
        raise ValueError("图层数量超出渲染限制。")
    for element in elements:
        width, height = _layer_dimensions(element)
        if element["type"] == "shape" and element.get("shape") == "soft-shadow":
            blur = int(element.get("blur", 20))
            if blur < 0:
                raise ValueError("阴影模糊半径必须为非负数。")
            width += blur * 4
            height += blur * 4
        if element["type"] == "text" and int(element.get("fontSize", 40)) > _MAX_FONT_SIZE:
            raise ValueError("字号超出渲染限制。")
        pixels += _checked_pixels(width, height)
        rotation = float(element.get("rotation", 0)) % 360
        if rotation in (90, 270):
            pixels += width * height
        elif rotation not in (0, 180):
            angle = math.radians(rotation)
            sine, cosine = abs(math.sin(angle)), abs(math.cos(angle))
            pixels += _checked_pixels(
                math.ceil(width * cosine + height * sine) + 1,
                math.ceil(width * sine + height * cosine) + 1,
            )
        if pixels > _MAX_DOCUMENT_PIXELS:
            raise ValueError("图层总像素数超出渲染限制。")


class PosterRenderer:
    """Resolve trusted local assets and render poster document layers."""

    def __init__(
        self,
        *,
        generated_dir: Path,
        works_dir: Path,
        decoration_dir: Path,
        poster_design_dir: Path,
    ) -> None:
        self.generated_dir = generated_dir.resolve()
        self.works_dir = works_dir.resolve()
        self.decoration_dir = decoration_dir.resolve()
        self.poster_design_dir = poster_design_dir.resolve()

    @staticmethod
    def _within(root: Path, relative: str) -> Path:
        resolved = (root / Path(relative)).resolve()
        if root not in resolved.parents:
            raise ValueError("非法资源路径。")
        return resolved

    def asset_path(self, url: str, *, works_root: Path | None = None) -> Path:
        if url.startswith("/works-static/"):
            root = (works_root or self.works_dir).resolve()
            return self._within(root, url[len("/works-static/"):])
        roots = {
            "/generated/": self.generated_dir,
            "/decorations/": self.decoration_dir,
            "/poster-design-static/": self.poster_design_dir,
        }
        for prefix, root in roots.items():
            if url.startswith(prefix):
                return self._within(root, url[len(prefix):])
        raise ValueError("只允许渲染本系统、作品或 poster-design 的本地资源。")

    @staticmethod
    def _rotated_layer(layer: Image.Image, rotation: float) -> Image.Image:
        if not rotation:
            return layer
        return layer.rotate(
            -rotation,
            expand=True,
            resample=Image.Resampling.BICUBIC,
        )

    @classmethod
    def _composite_element(
        cls,
        poster: Image.Image,
        layer: Image.Image,
        x: int,
        y: int,
        width: int,
        height: int,
        rotation: float,
    ) -> None:
        rotated = cls._rotated_layer(layer, rotation)
        paste_x = round(x + width / 2 - rotated.width / 2)
        paste_y = round(y + height / 2 - rotated.height / 2)
        poster.alpha_composite(rotated, (paste_x, paste_y))

    def render(
        self,
        document: dict[str, Any],
        *,
        works_root: Path | None = None,
        asset_resolver: Callable[..., Path] | None = None,
    ) -> Image.Image:
        resolve_asset = asset_resolver or self.asset_path
        canvas = document["canvas"]
        size = (int(canvas["width"]), int(canvas["height"]))
        elements = document.get("elements", [])
        _validate_render_dimensions(size, elements)
        background_url = canvas.get("backgroundImage")
        if background_url:
            with Image.open(resolve_asset(background_url, works_root=works_root)) as opened:
                poster = opened.convert("RGBA").resize(size, Image.Resampling.LANCZOS)
        else:
            poster = Image.new("RGBA", size, canvas.get("backgroundColor", "#f8f4f5"))

        for element in sorted(elements, key=lambda item: item.get("zIndex", 0)):
            x, y = round(float(element["x"])), round(float(element["y"]))
            width, height = _layer_dimensions(element)
            if element["type"] == "image":
                with Image.open(resolve_asset(element["src"], works_root=works_root)) as opened:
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
                    silhouette = self._rotated_layer(silhouette, rotation)
                    shadow.alpha_composite(
                        silhouette,
                        (
                            round(x + width / 2 - silhouette.width / 2 + 18),
                            round(y + height / 2 - silhouette.height / 2 + 24),
                        ),
                    )
                    poster = Image.alpha_composite(
                        poster,
                        shadow.filter(ImageFilter.GaussianBlur(22)),
                    )
                self._composite_element(poster, layer, x, y, width, height, rotation)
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
                self._composite_element(
                    poster, layer, x, y, width, height,
                    float(element.get("rotation", 0)),
                )
            elif element["type"] == "shape" and element.get("shape") == "soft-shadow":
                fill = str(element.get("fill", "#ffffff"))
                rgb = tuple(int(fill[index:index + 2], 16) for index in (1, 3, 5))
                alpha = round(float(element.get("opacity", 0.18)) * 255)
                blur = int(element.get("blur", 20))
                pad = blur * 2
                layer = Image.new(
                    "RGBA",
                    (width + pad * 2, height + pad * 2),
                    (0, 0, 0, 0),
                )
                ImageDraw.Draw(layer).ellipse(
                    (pad, pad, pad + width - 1, pad + height - 1),
                    fill=(*rgb, alpha),
                )
                layer = layer.filter(ImageFilter.GaussianBlur(blur))
                self._composite_element(
                    poster, layer, x - pad, y - pad,
                    width + pad * 2, height + pad * 2,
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
                shape_draw.line(
                    (width - 1, height - 1, width - 1 - arm, height - 1),
                    fill=color,
                    width=line_width,
                )
                shape_draw.line(
                    (width - 1, height - 1, width - 1, height - 1 - arm),
                    fill=color,
                    width=line_width,
                )
                dot = max(2, round(min(width, height) * 0.1))
                shape_draw.ellipse(
                    (width / 2 - dot, height / 2 - dot, width / 2 + dot, height / 2 + dot),
                    fill=color,
                )
                self._composite_element(
                    poster, layer, x, y, width, height,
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
                                stroke_width=stroke,
                                stroke_fill=color,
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
                    for line_index, (line, measured) in enumerate(zip(lines, layout.lines)):
                        span = measured.width
                        line_alignments = element.get("lineAlignments") or []
                        line_align = (
                            str(line_alignments[line_index])
                            if line_index < len(line_alignments)
                            else align
                        )
                        if line_align == "justify":
                            line_left = 0.0
                        elif line_align == "center":
                            line_left = max(0.0, (width - span) / 2)
                        elif line_align == "right":
                            line_left = max(0.0, width - span)
                        else:
                            line_left = 0.0
                        line_top = block_top + line_index * layout.line_height
                        origin_x = line_left - measured.left
                        origin_y = line_top - measured.top
                        if measured.cursor_positions:
                            for character, cursor in zip(line, measured.cursor_positions):
                                draw.text(
                                    (origin_x + cursor, origin_y),
                                    character,
                                    font=font,
                                    fill=color,
                                    stroke_width=stroke,
                                    stroke_fill=color,
                                )
                        else:
                            draw.text(
                                (origin_x, origin_y),
                                line,
                                font=font,
                                fill=color,
                                stroke_width=stroke,
                                stroke_fill=color,
                            )
                opacity = max(0.0, min(1.0, float(element.get("opacity", 1))))
                if opacity < 0.999:
                    alpha = layer.getchannel("A").point(lambda value: round(value * opacity))
                    layer.putalpha(alpha)
                self._composite_element(
                    poster, layer, x, y, width, height,
                    float(element.get("rotation", 0)),
                )
        return poster.convert("RGB")
