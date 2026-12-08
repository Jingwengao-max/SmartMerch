"""Shared Pillow text metrics and line geometry used by export rendering."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from PIL import ImageDraw, ImageFont


@dataclass(frozen=True)
class TextLineLayout:
    text: str
    left: float
    top: float
    right: float
    bottom: float
    cursor_positions: tuple[float, ...]

    @property
    def width(self) -> float:
        return max(0.0, self.right - self.left)

    @property
    def height(self) -> float:
        return max(0.0, self.bottom - self.top)


@dataclass(frozen=True)
class TextLayout:
    lines: tuple[TextLineLayout, ...]
    width: float
    height: float
    line_height: float


@dataclass(frozen=True)
class VerticalCharLayout:
    character: str
    left: float
    top: float
    right: float
    bottom: float


@dataclass(frozen=True)
class VerticalColumnLayout:
    characters: tuple[VerticalCharLayout, ...]
    width: float
    height: float


@dataclass(frozen=True)
class VerticalTextLayout:
    columns: tuple[VerticalColumnLayout, ...]
    width: float
    height: float
    column_gap: float


def _line_bbox(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    letter_spacing: float,
    stroke_width: int,
) -> tuple[float, float, float, float, tuple[float, ...]]:
    if not text:
        return 0.0, 0.0, 0.0, float(font.size), ()

    spacing = max(0.0, float(letter_spacing))
    if not spacing:
        box = draw.textbbox(
            (0, 0),
            text,
            font=font,
            stroke_width=stroke_width,
        )
        return (
            float(box[0]),
            float(box[1]),
            float(box[2]),
            float(box[3]),
            (),
        )

    cursor = 0.0
    positions: list[float] = []
    boxes: list[tuple[float, float, float, float]] = []
    for character in text:
        positions.append(cursor)
        boxes.append(tuple(
            float(value)
            for value in draw.textbbox(
                (cursor, 0),
                character,
                font=font,
                stroke_width=stroke_width,
            )
        ))
        cursor += draw.textlength(character, font=font) + spacing
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
        tuple(positions),
    )


def measure_text_layout(
    draw: ImageDraw.ImageDraw,
    content: str,
    font: ImageFont.FreeTypeFont,
    *,
    line_height: float,
    letter_spacing: float,
    line_spacings: Sequence[float] = (),
    stroke_width: int = 0,
) -> TextLayout:
    """Measure visible glyph bounds instead of nominal font ascent/descent."""
    source_lines = content.splitlines() or [""]
    advance = max(1.0, float(line_height))
    measured: list[TextLineLayout] = []
    max_width = 0.0
    max_bottom = 0.0
    for index, text in enumerate(source_lines):
        spacing = (
            float(line_spacings[index])
            if index < len(line_spacings)
            else float(letter_spacing)
        )
        left, top, right, bottom, positions = _line_bbox(
            draw,
            text,
            font,
            spacing,
            stroke_width,
        )
        line = TextLineLayout(
            text=text,
            left=left,
            top=top,
            right=right,
            bottom=bottom,
            cursor_positions=positions,
        )
        measured.append(line)
        max_width = max(max_width, line.width)
        max_bottom = max(max_bottom, index * advance + line.height)
    return TextLayout(
        lines=tuple(measured),
        width=max_width,
        height=max_bottom,
        line_height=advance,
    )


def measure_vertical_text_layout(
    draw: ImageDraw.ImageDraw,
    content: str,
    font: ImageFont.FreeTypeFont,
    *,
    available_height: float,
    column_gap: float,
    letter_spacing: float,
    stroke_width: int = 0,
) -> VerticalTextLayout:
    """Lay out Chinese-style vertical writing, top-to-bottom and right-to-left."""
    max_height = max(1.0, float(available_height))
    gap = max(1.0, float(column_gap))
    spacing = max(0.0, float(letter_spacing))
    columns: list[VerticalColumnLayout] = []

    def append_column(characters: list[VerticalCharLayout]) -> None:
        if not characters:
            columns.append(VerticalColumnLayout((), 0.0, 0.0))
            return
        columns.append(VerticalColumnLayout(
            characters=tuple(characters),
            width=max(item.right for item in characters) - min(item.left for item in characters),
            height=max(
                0.0,
                sum(
                    max(float(font.size), item.bottom - item.top)
                    for item in characters
                )
                + max(0, len(characters) - 1) * spacing,
            ),
        ))

    for paragraph in content.splitlines() or [""]:
        current: list[VerticalCharLayout] = []
        cursor = 0.0
        for character in paragraph:
            box = draw.textbbox(
                (0, 0),
                character,
                font=font,
                stroke_width=stroke_width,
            )
            item = VerticalCharLayout(
                character=character,
                left=float(box[0]),
                top=float(box[1]),
                right=float(box[2]),
                bottom=float(box[3]),
            )
            advance = max(float(font.size), item.bottom - item.top) + spacing
            if current and cursor + (item.bottom - item.top) > max_height:
                append_column(current)
                current = []
                cursor = 0.0
            current.append(item)
            cursor += advance
        append_column(current)

    visible = [column for column in columns if column.characters]
    width = (
        sum(column.width for column in visible)
        + max(0, len(visible) - 1) * gap
    )
    height = max((column.height for column in visible), default=0.0)
    return VerticalTextLayout(
        columns=tuple(columns),
        width=width,
        height=height,
        column_gap=gap,
    )
