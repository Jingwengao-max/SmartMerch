"""Measure and constrain rendered text inside each element's own bbox."""

from __future__ import annotations

from typing import Any

from PIL import Image, ImageDraw

from layout_engine import load_font
from text_layout import measure_text_layout, measure_vertical_text_layout


def _measure(
    element: dict[str, Any],
    font_size: int,
    line_height: float,
    letter_spacing: float,
    line_spacings: list[float],
) -> dict[str, Any]:
    content = str(element.get("content", ""))
    lines = content.splitlines() or [""]
    weight = int(element.get("fontWeight", 400))
    family = str(element.get("fontFamily", "sans"))
    font = load_font(font_size, weight, family)
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    if element.get("writingMode") == "vertical":
        vertical = measure_vertical_text_layout(
            draw,
            content,
            font,
            available_height=float(element.get("height", 0)),
            column_gap=max(font_size, line_height),
            letter_spacing=letter_spacing,
        )
        return {
            "width": round(vertical.width, 3),
            "height": round(vertical.height, 3),
            "lineWidths": [round(column.width, 3) for column in vertical.columns],
            "lineHeight": round(max(font_size, line_height), 3),
            "letterSpacing": round(letter_spacing, 3),
            "fontSize": font_size,
        }
    layout = measure_text_layout(
        draw,
        content,
        font,
        line_height=max(font_size, line_height),
        letter_spacing=letter_spacing,
        line_spacings=line_spacings,
    )
    alignments = element.get("lineAlignments") or []
    widths = [
        float(element.get("width", 0))
        if index < len(alignments)
        and alignments[index] == "justify"
        and len(line.text) > 1
        else line.width
        for index, line in enumerate(layout.lines)
    ]
    return {
        "width": round(max(widths, default=0.0), 3),
        "height": round(layout.height, 3),
        "lineWidths": [round(value, 3) for value in widths],
        "lineHeight": round(max(font_size, line_height), 3),
        "letterSpacing": round(letter_spacing, 3),
        "fontSize": font_size,
    }


def text_box_report(element: dict[str, Any]) -> dict[str, Any]:
    if element.get("type") != "text":
        return {"fits": True, "width": 0, "height": 0}
    width = float(element.get("width", 0))
    height = float(element.get("height", 0))
    font_size = max(1, int(element.get("fontSize", 40)))
    line_height = float(element.get("lineHeight", font_size * 1.18))
    letter_spacing = float(element.get("letterSpacing", 0))
    line_spacings = [
        float(value)
        for value in (element.get("lineSpacings") or [])
    ]
    measured = _measure(
        element,
        font_size,
        line_height,
        letter_spacing,
        line_spacings,
    )
    measured["boxWidth"] = round(width, 3)
    measured["boxHeight"] = round(height, 3)
    measured["fits"] = (
        measured["width"] <= width + 0.5
        and measured["height"] <= height + 0.5
    )
    return measured


def fit_text_to_box(
    element: dict[str, Any],
    minimum_font_size: int = 4,
) -> dict[str, Any]:
    """Shrink typography until the rendered text fits its own JSON box."""
    if element.get("type") != "text":
        return text_box_report(element)
    report = text_box_report(element)
    if element.get("preserveReferenceFontSize"):
        element["textFit"] = report
        return report
    if report["fits"]:
        element["textFit"] = report
        return report

    original_size = max(minimum_font_size, int(element.get("fontSize", 40)))
    original_line_height = float(element.get("lineHeight", original_size * 1.18))
    original_spacing = float(element.get("letterSpacing", 0))
    original_line_spacings = [
        float(value)
        for value in (element.get("lineSpacings") or [])
    ]
    best = report
    for size in range(original_size - 1, minimum_font_size - 1, -1):
        ratio = size / max(1, original_size)
        line_height = max(size, round(original_line_height * ratio))
        spacing = original_spacing * ratio
        line_spacings = [
            max(0.0, value * ratio)
            for value in original_line_spacings
        ]
        measured = _measure(
            element,
            size,
            line_height,
            spacing,
            line_spacings,
        )
        measured["boxWidth"] = report["boxWidth"]
        measured["boxHeight"] = report["boxHeight"]
        measured["fits"] = (
            measured["width"] <= report["boxWidth"] + 0.5
            and measured["height"] <= report["boxHeight"] + 0.5
        )
        best = measured
        if measured["fits"]:
            element["fontSize"] = size
            element["lineHeight"] = line_height
            element["letterSpacing"] = spacing
            if original_line_spacings:
                element["lineSpacings"] = line_spacings
            element["textFit"] = measured
            return measured

    # Extremely malformed boxes can still be impossible. Keep the smallest
    # typography and expose the failure instead of silently overflowing.
    element["fontSize"] = minimum_font_size
    element["lineHeight"] = minimum_font_size
    element["letterSpacing"] = 0
    if original_line_spacings:
        element["lineSpacings"] = [0.0 for _ in original_line_spacings]
    element["textFit"] = best
    return best
