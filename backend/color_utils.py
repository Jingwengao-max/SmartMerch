"""Shared color sampling and contrast helpers."""

from __future__ import annotations

import re
from collections import Counter
from typing import Iterable

from PIL import Image


HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def rgb_tuple(value: object) -> tuple[int, int, int] | None:
    text = str(value or "").strip()
    if not HEX_COLOR.fullmatch(text):
        return None
    return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)


def rgb_hex(red: int, green: int, blue: int) -> str:
    return (
        f"#{max(0, min(255, round(red))):02x}"
        f"{max(0, min(255, round(green))):02x}"
        f"{max(0, min(255, round(blue))):02x}"
    )


def color_distance(first: object, second: object) -> float:
    first_rgb = rgb_tuple(first)
    second_rgb = rgb_tuple(second)
    if first_rgb is None or second_rgb is None:
        return 0.0
    return sum(
        (left - right) ** 2
        for left, right in zip(first_rgb, second_rgb)
    ) ** 0.5


def dominant_color(
    image: Image.Image,
    bbox: Iterable[float] | None = None,
) -> str:
    """Return the dominant visible color, ignoring transparent and edge noise."""
    rgba = image.convert("RGBA")
    if bbox is not None:
        left, top, width, height = (float(value) for value in bbox)
        crop = rgba.crop((
            max(0, round(left * rgba.width)),
            max(0, round(top * rgba.height)),
            min(rgba.width, round((left + width) * rgba.width)),
            min(rgba.height, round((top + height) * rgba.height)),
        ))
        if crop.width > 0 and crop.height > 0:
            rgba = crop
    rgba.thumbnail((128, 128), Image.Resampling.LANCZOS)
    pixel_data = (
        rgba.get_flattened_data()
        if hasattr(rgba, "get_flattened_data")
        else rgba.getdata()
    )
    pixels = [
        (red, green, blue)
        for red, green, blue, alpha in pixel_data
        if alpha >= 48
    ]
    if not pixels:
        return "#ffffff"

    buckets: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    for pixel in pixels:
        bucket = tuple(channel // 16 for channel in pixel)
        buckets.setdefault(bucket, []).append(pixel)

    def score(items: list[tuple[int, int, int]]) -> float:
        red = sum(item[0] for item in items) / len(items)
        green = sum(item[1] for item in items) / len(items)
        blue = sum(item[2] for item in items) / len(items)
        saturation = max(red, green, blue) - min(red, green, blue)
        return len(items) * (1 + saturation / 255 * 0.35)

    selected = max(buckets.values(), key=score)
    return rgb_hex(
        sum(item[0] for item in selected) / len(selected),
        sum(item[1] for item in selected) / len(selected),
        sum(item[2] for item in selected) / len(selected),
    )


def distinct_color_from_background(color: object, background: object) -> str:
    """Preserve the source hue while moving a color away from the background."""
    source = rgb_tuple(color)
    backdrop = rgb_tuple(background)
    if source is None:
        return "#888888"
    if backdrop is None or color_distance(rgb_hex(*source), rgb_hex(*backdrop)) >= 28:
        return rgb_hex(*source)
    backdrop_brightness = sum(backdrop) / 3
    if backdrop_brightness >= 150:
        adjusted = tuple(round(channel * 0.68) for channel in source)
    else:
        adjusted = tuple(round(channel + (255 - channel) * 0.42) for channel in source)
    if color_distance(rgb_hex(*adjusted), rgb_hex(*backdrop)) < 28:
        adjusted = tuple(
            round(channel * 0.45) if backdrop_brightness >= 150
            else round(channel + (255 - channel) * 0.68)
            for channel in source
        )
    return rgb_hex(*adjusted)


def most_contrasting_color(
    candidates: Iterable[object],
    background: object,
) -> str:
    colors = [str(item) for item in candidates if rgb_tuple(item) is not None]
    if not colors:
        return ""
    return max(colors, key=lambda item: color_distance(item, background))
