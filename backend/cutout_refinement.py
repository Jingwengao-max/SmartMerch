"""Shared alpha-matte quality checks and light edge refinement."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

import numpy as np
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


def smooth_foreground_boundary(
    image: Image.Image,
    radius: float = 1.0,
) -> Image.Image:
    """Round staircase/jagged cutout edges while keeping the interior solid."""
    rgba = image.convert("RGBA")
    radius = max(0.0, float(radius))
    if radius <= 0:
        return rgba
    alpha = rgba.getchannel("A")
    blurred = alpha.filter(ImageFilter.GaussianBlur(radius))
    low, high = 32, 223
    scale = 255.0 / (high - low)
    sharpened = blurred.point(
        lambda value: (
            0
            if value <= low
            else 255
            if value >= high
            else round((value - low) * scale)
        )
    )
    fringe = max(0.25, min(0.5, radius * 0.35))
    rgba.putalpha(sharpened.filter(ImageFilter.GaussianBlur(fringe)))
    return rgba


def solidify_foreground_interior(
    image: Image.Image,
    source: Image.Image | None = None,
    *,
    threshold: int = 1,
    hole_area_ratio: float = 0.05,
) -> Image.Image:
    """Remove partial alpha from the foreground interior while keeping its outer edge.

    Segmentation and colour keying often leave foreground pixels partially
    transparent even though the object is not intended to be translucent.
    Existing foreground is solidified. Small enclosed pinholes are repaired,
    while large transparent areas—including holes inside rings, handles and
    multi-boundary shapes—remain transparent. The one-pixel rim is left
    untouched for antialiasing.
    """
    rgba = image.convert("RGBA")
    pixels = np.asarray(rgba, dtype=np.uint8).copy()
    alpha = pixels[..., 3]
    if not np.any(alpha >= threshold):
        return rgba

    from scipy import ndimage

    supported = alpha >= threshold
    filled = ndimage.binary_fill_holes(supported)
    enclosed_holes = filled & ~supported
    repaired_holes = np.zeros_like(supported)
    if np.any(enclosed_holes):
        labels, count = ndimage.label(
            enclosed_holes,
            structure=np.ones((3, 3), dtype=np.uint8),
        )
        if count:
            areas = np.bincount(labels.ravel())
            max_area = max(
                64,
                round(rgba.width * rgba.height * hole_area_ratio),
            )
            small_labels = np.nonzero(
                (areas > 0) & (areas <= max_area)
            )[0]
            if len(small_labels):
                repaired_holes = np.isin(labels, small_labels)

    interior = ndimage.binary_erosion(
        supported,
        iterations=1,
        border_value=0,
    )
    if not np.any(interior) and not np.any(repaired_holes):
        return rgba
    # Existing partial-alpha foreground plus repaired small holes become
    # opaque. Larger transparent boundary regions stay untouched.
    opaque_foreground = (
        interior & (pixels[..., 3] > 0)
    ) | repaired_holes

    if source is not None:
        source_rgba = source.convert("RGBA")
        if source_rgba.size != rgba.size:
            source_rgba = source_rgba.resize(rgba.size, Image.Resampling.LANCZOS)
        source_pixels = np.asarray(source_rgba, dtype=np.uint8)
        # Restore original RGB only where alpha was weakened by
        # segmentation/keying, so fully opaque pixels keep decontaminated RGB.
        restore = opaque_foreground & (pixels[..., 3] < 250)
        pixels[restore, :3] = source_pixels[restore, :3]
    else:
        cleared = opaque_foreground & (pixels[..., 3] == 0)
        if np.any(cleared):
            nearest = ndimage.distance_transform_edt(
                pixels[..., 3] == 0,
                return_distances=False,
                return_indices=True,
            )
            pixels[cleared, :3] = pixels[
                nearest[0][cleared],
                nearest[1][cleared],
                :3,
            ]

    pixels[opaque_foreground, 3] = 255
    return Image.fromarray(pixels, "RGBA")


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

    auto = solidify_foreground_interior(auto, original)
    auto = smooth_foreground_boundary(
        auto,
        radius=max(0.8, min(original.size) * 0.001),
    )
    rgb = Image.composite(original.convert("RGB"), auto.convert("RGB"), keep)
    # Kept brush strokes are deliberate foreground additions and are opaque.
    # Erase strokes are applied afterwards so they stay fully transparent.
    alpha = ImageChops.lighter(auto.getchannel("A"), keep)
    alpha = ImageChops.multiply(alpha, ImageChops.invert(erase))
    result = rgb.convert("RGBA")
    result.putalpha(alpha)
    return soften_alpha_edges(result, 0.3)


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
    auto = solidify_foreground_interior(auto, original)
    boundary_radius = max(0.8, min(original.size) * 0.001)
    auto = smooth_foreground_boundary(auto, boundary_radius)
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
    guided_crop = solidify_foreground_interior(
        guided_crop,
        original.crop(crop_box),
    )
    guided_crop = smooth_foreground_boundary(guided_crop, boundary_radius)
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
    return soften_alpha_edges(result, 0.3)


def save_cutout_variants(
    image: Image.Image,
    full_size_target: Path,
    cropped_target: Path,
) -> Image.Image:
    """Save one full-size editor image and one tightly cropped generation image."""
    rgba = image.convert("RGBA")
    bounds = rgba.getchannel("A").getbbox()
    if not bounds:
        raise ValueError("涂抹后没有保留任何可见主体。")
    full_size_target.parent.mkdir(parents=True, exist_ok=True)
    cropped_target.parent.mkdir(parents=True, exist_ok=True)
    rgba.save(full_size_target)
    cropped = rgba.crop(bounds)
    cropped.save(cropped_target)
    return cropped
