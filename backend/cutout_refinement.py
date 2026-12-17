"""Shared alpha-matte quality checks and light edge refinement."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageChops, ImageFilter


def matting_mode(env_name: str, default: str = "auto") -> str:
    """Return auto, always, or off from a user-facing environment setting."""
    value = os.getenv(env_name, "").strip().lower()
    if not value:
        return default
    if value in {"1", "true", "yes", "on", "always"}:
        return "always"
    if value in {"0", "false", "no", "off", "never"}:
        return "off"
    return "auto"


def alpha_profile(image: Image.Image) -> dict[str, Any]:
    """Measure whether a mask has useful soft transitions and clean borders."""
    alpha = image.convert("RGBA").getchannel("A")
    histogram = alpha.histogram()
    visible = sum(histogram[17:])
    partial = sum(histogram[17:240])
    width, height = alpha.size
    band = max(2, round(min(width, height) * 0.035))
    border_values = []
    border_values.extend(alpha.crop((0, 0, width, band)).get_flattened_data())
    border_values.extend(alpha.crop((0, height - band, width, height)).get_flattened_data())
    border_values.extend(alpha.crop((0, 0, band, height)).get_flattened_data())
    border_values.extend(alpha.crop((width - band, 0, width, height)).get_flattened_data())
    border_visible = sum(value > 16 for value in border_values) / max(1, len(border_values))
    return {
        "visiblePixels": visible,
        "partialRatio": round(partial / max(1, visible), 6),
        "visibleBorderRatio": round(border_visible, 6),
    }


def needs_alpha_refinement(image: Image.Image) -> tuple[bool, dict[str, Any]]:
    """Use matting only for hard-edged or still-contaminated masks."""
    profile = alpha_profile(image)
    needs = (
        profile["visiblePixels"] == 0
        or profile["partialRatio"] < 0.005
        or profile["visibleBorderRatio"] > 0.35
    )
    return needs, profile


def soften_alpha_edges(image: Image.Image, radius: float = 0.3) -> Image.Image:
    """Apply a small final antialias pass without changing the silhouette."""
    rgba = image.convert("RGBA")
    rgba.putalpha(rgba.getchannel("A").filter(ImageFilter.GaussianBlur(radius)))
    return rgba


def harden_alpha(image: Image.Image, threshold: int = 1) -> Image.Image:
    """Make the final alpha strictly binary: transparent or fully opaque."""
    rgba = image.convert("RGBA")
    cutoff = max(1, min(255, int(threshold)))
    rgba.putalpha(
        rgba.getchannel("A").point(
            lambda value: 255 if value >= cutoff else 0
        )
    )
    return rgba


def smooth_binary_alpha(image: Image.Image, radius: float = 1.5) -> Image.Image:
    """Round binary cutout edges and close tiny pinholes while keeping 0/255."""
    import numpy as np
    from scipy import ndimage

    rgba = harden_alpha(image)
    alpha = np.asarray(rgba.getchannel("A"), dtype=np.uint8) > 0
    if not np.any(alpha):
        return rgba
    pixel_radius = max(2, min(4, round(float(radius))))
    yy, xx = np.ogrid[
        -pixel_radius:pixel_radius + 1,
        -pixel_radius:pixel_radius + 1,
    ]
    structure = (xx * xx + yy * yy) <= pixel_radius * pixel_radius
    # Closing fills small pits/pinholes; opening trims one-pixel burrs.
    alpha = ndimage.binary_closing(alpha, structure=structure)
    alpha = ndimage.binary_opening(alpha, structure=structure)
    mask = Image.fromarray(np.where(alpha, 255, 0).astype(np.uint8), "L")
    smoothed = mask.filter(ImageFilter.GaussianBlur(float(radius)))
    binary = smoothed.point(lambda value: 255 if value >= 128 else 0)
    rgba.putalpha(binary)
    return rgba


def refine_cutout_with_masks(
    source: Image.Image,
    automatic: Image.Image,
    keep_mask: Image.Image,
    erase_mask: Image.Image,
    *,
    feather_radius: float = 1.2,
) -> Image.Image:
    """Merge rough keep/erase brush strokes into an automatic alpha matte."""
    original = source.convert("RGBA")
    auto = automatic.convert("RGBA")
    if auto.size != original.size:
        auto = auto.resize(original.size, Image.Resampling.LANCZOS)
    keep = keep_mask.convert("L").resize(original.size, Image.Resampling.LANCZOS)
    erase = erase_mask.convert("L").resize(original.size, Image.Resampling.LANCZOS)
    if feather_radius > 0:
        keep = keep.filter(ImageFilter.GaussianBlur(feather_radius))
        erase = erase.filter(ImageFilter.GaussianBlur(feather_radius))

    rgb = Image.composite(original.convert("RGB"), auto.convert("RGB"), keep)
    keep_alpha = ImageChops.multiply(keep, original.getchannel("A"))
    alpha = ImageChops.lighter(auto.getchannel("A"), keep_alpha)
    alpha = ImageChops.multiply(alpha, ImageChops.invert(erase))
    result = rgb.convert("RGBA")
    result.putalpha(alpha)
    return smooth_binary_alpha(
        result,
        radius=max(2.0, min(original.size) * 0.0018),
    )


def refine_cutout_with_model_masks(
    source: Image.Image,
    automatic: Image.Image,
    keep_mask: Image.Image,
    erase_mask: Image.Image,
    segment: Callable[[Image.Image], Image.Image],
    *,
    feather_radius: float = 1.2,
) -> Image.Image:
    """Re-run segmentation around painted hints, then apply erase constraints."""
    original = source.convert("RGBA")
    auto = automatic.convert("RGBA")
    if auto.size != original.size:
        auto = auto.resize(original.size, Image.Resampling.LANCZOS)
    keep = keep_mask.convert("L").resize(original.size, Image.Resampling.LANCZOS)
    erase = erase_mask.convert("L").resize(original.size, Image.Resampling.LANCZOS)
    active = ImageChops.lighter(keep, erase)
    active_box = active.point(lambda value: 255 if value > 8 else 0).getbbox()
    if active_box is None:
        return auto

    margin = max(
        24,
        round(min(original.size) * 0.12),
    )
    left = max(0, active_box[0] - margin)
    top = max(0, active_box[1] - margin)
    right = min(original.width, active_box[2] + margin)
    bottom = min(original.height, active_box[3] + margin)
    crop_box = (left, top, right, bottom)
    guided_crop = segment(original.crop(crop_box)).convert("RGBA")
    if guided_crop.size != (right - left, bottom - top):
        guided_crop = guided_crop.resize((right - left, bottom - top), Image.Resampling.LANCZOS)

    guided = Image.new("RGBA", original.size, (0, 0, 0, 0))
    guided.alpha_composite(guided_crop, (left, top))
    if feather_radius > 0:
        keep = keep.filter(ImageFilter.GaussianBlur(feather_radius))
        erase = erase.filter(ImageFilter.GaussianBlur(feather_radius))

    rgb = Image.composite(guided.convert("RGB"), auto.convert("RGB"), keep)
    alpha = Image.composite(guided.getchannel("A"), auto.getchannel("A"), keep)
    alpha = ImageChops.multiply(alpha, ImageChops.invert(erase))
    result = rgb.convert("RGBA")
    result.putalpha(alpha)
    return smooth_binary_alpha(
        result,
        radius=max(2.0, min(original.size) * 0.0018),
    )


def save_cutout_variants(
    image: Image.Image,
    full_size_target: Path,
    cropped_target: Path,
) -> Image.Image:
    """Save one full-size editor image and one tightly cropped generation image."""
    rgba = harden_alpha(image)
    bounds = rgba.getchannel("A").getbbox()
    if not bounds:
        raise ValueError("涂抹后没有保留任何可见主体。")
    full_size_target.parent.mkdir(parents=True, exist_ok=True)
    cropped_target.parent.mkdir(parents=True, exist_ok=True)
    rgba.save(full_size_target)
    cropped = rgba.crop(bounds)
    cropped.save(cropped_target)
    return cropped
