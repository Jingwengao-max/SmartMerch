"""Generate deterministic, subtle textures on top of a solid poster color."""

from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np
from PIL import Image, ImageFilter


TEXTURE_IDS = ("none", "paper", "linen", "concrete", "canvas", "grain")


def normalize_texture(value: Any) -> str:
    texture = str(value or "none").strip().lower()
    return texture if texture in TEXTURE_IDS else "none"


def normalize_intensity(value: Any, default: float = 0.12) -> float:
    try:
        intensity = float(value)
    except (TypeError, ValueError):
        intensity = default
    return max(0.0, min(0.45, intensity))


def normalize_scale(value: Any, default: float = 1.0) -> float:
    try:
        scale = float(value)
    except (TypeError, ValueError):
        scale = default
    return max(0.5, min(4.0, scale))


def _seed(value: Any) -> int:
    digest = hashlib.sha256(str(value or "smartmerch").encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "little")


def _noise_layer(
    size: tuple[int, int],
    rng: np.random.Generator,
    *,
    resolution: int,
    blur: float,
) -> np.ndarray:
    width, height = size
    short_edge = min(width, height)
    source_size = max(8, min(256, round(resolution)))
    source = rng.random((source_size, source_size), dtype=np.float32)
    image = Image.fromarray(
        np.clip(source * 255, 0, 255).astype(np.uint8),
        mode="L",
    ).resize(size, Image.Resampling.BICUBIC)
    image = image.filter(ImageFilter.GaussianBlur(max(0.0, blur)))
    return np.asarray(image, dtype=np.float32) / 255.0


def _texture_mask(
    size: tuple[int, int],
    texture: str,
    scale: float,
    token: Any,
) -> np.ndarray:
    rng = np.random.default_rng(_seed(f"{texture}|{scale}|{token}"))
    width, height = size
    short_edge = max(1, min(width, height))
    fine = _noise_layer(
        size,
        rng,
        resolution=round(short_edge / max(0.5, scale)),
        blur=0.35 / scale,
    )
    broad = _noise_layer(
        size,
        rng,
        resolution=round(short_edge / (7.0 * scale)),
        blur=1.2 / scale,
    )

    if texture == "paper":
        return 0.72 * fine + 0.28 * broad
    if texture == "concrete":
        return 0.38 * fine + 0.62 * broad
    if texture == "grain":
        return fine

    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    if texture == "linen":
        warp = 0.5 + 0.5 * np.sin((xx + yy * 0.16) / max(1.0, 2.8 * scale))
        weft = 0.5 + 0.5 * np.sin((yy - xx * 0.12) / max(1.0, 3.4 * scale))
        return 0.42 * fine + 0.36 * warp + 0.22 * weft
    if texture == "canvas":
        warp = 0.5 + 0.5 * np.sin(xx / max(1.0, 1.7 * scale) * math.pi)
        weft = 0.5 + 0.5 * np.sin(yy / max(1.0, 1.7 * scale) * math.pi)
        return 0.34 * fine + 0.38 * warp + 0.28 * weft
    return np.full((height, width), 0.5, dtype=np.float32)


def build_textured_background(
    size: tuple[int, int],
    color: str,
    *,
    texture: Any = "none",
    intensity: Any = 0.12,
    scale: Any = 1.0,
    token: Any = "",
) -> Image.Image:
    """Return an RGB image whose hue stays constant while luminance varies."""
    width, height = max(1, int(size[0])), max(1, int(size[1]))
    texture_id = normalize_texture(texture)
    base = Image.new("RGB", (width, height), color)
    if texture_id == "none":
        return base

    amount = normalize_intensity(intensity)
    if amount <= 0:
        return base
    texture_scale = normalize_scale(scale, 1.0)
    mask = _texture_mask((width, height), texture_id, texture_scale, token)
    # Center the modulation around 1.0 so the average color remains unchanged.
    modulation = 1.0 + (mask - float(mask.mean())) * 2.0 * amount
    pixels = np.asarray(base, dtype=np.float32)
    textured = np.clip(pixels * modulation[..., None], 0, 255).astype(np.uint8)
    return Image.fromarray(textured, mode="RGB")
