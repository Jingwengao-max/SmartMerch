"""商品照片 → 自动抠图 → 模板库评分选优 → PNG 海报。"""

import argparse
import logging
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import numpy as np

# rembg -> pymatting imports numba while the module is initialized. Python
# 3.14's pythoncore installation cannot create numba's source locator cache,
# so the compatibility flag must be set before any indirect numba import.
if sys.version_info >= (3, 14):
    os.environ.setdefault("NUMBA_DISABLE_JIT", "1")

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from cutout_refinement import (
    matting_mode,
    needs_alpha_refinement,
    soften_alpha_edges as _soften_alpha_edges,
)
from layout_engine import CANVAS, extract_product_features, fit_text, load_templates, make_candidate

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
_REMBG_SESSION = None
_REMBG_MODEL = ""
_REMBG_REQUESTED = ""
_REMBG_INIT_LOCK = threading.Lock()
# Bound concurrent ONNX working sets on CPU-only deployments.
_REMBG_INFERENCE = threading.Lock()
_LOG = logging.getLogger("uvicorn.error")


def _alpha_bbox_coverage(image: Image.Image) -> float:
    alpha = image.getchannel("A")
    bounds = alpha.getbbox()
    if not bounds:
        return 0.0
    cropped = alpha.crop(bounds)
    visible = sum(cropped.histogram()[17:])
    return visible / max(1, cropped.width * cropped.height)


def _needs_background_removal(image: Image.Image) -> bool:
    """Reject transparent margins around an otherwise uncut rectangular image."""
    if image.getchannel("A").getextrema()[0] >= 250:
        return True
    return _alpha_bbox_coverage(image) > 0.94


def _detect_border_background(image: Image.Image) -> tuple[int, int, int] | None:
    """Detect a uniform studio backdrop from the four outer strips."""
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    width, height = rgba.size
    band = min(width, height, max(3, round(min(width, height) * 0.035)))
    sides = [
        np.asarray(rgba.crop(box))
        for box in ((0, 0, width, band), (0, height - band, width, height),
                    (0, 0, band, height), (width - band, 0, width, height))
    ]
    visible_sides = [side[side[..., 3] > 16] for side in sides]
    visible = [side for side in visible_sides if side.size]
    if not visible:
        return None
    samples = np.concatenate(visible, axis=0)
    if samples.shape[0] / max(1, sum(side.shape[0] * side.shape[1] for side in sides)) < 0.65:
        return None
    # Pack the same 5-bit RGB bins into integers instead of sorting RGB tuples.
    red, green, blue = (samples[:, :3].astype(np.uint16) >> 3).T
    bins = (red << 10) | (green << 5) | blue
    counts = np.bincount(bins)
    dominant = int(counts.argmax())
    if counts[dominant] < 0.78 * len(samples):
        return None
    in_bin = bins == dominant
    color = tuple(
        int(round(value))
        for value in np.median(samples[in_bin, :3], axis=0)
    )
    side_supports = []
    for side in visible_sides:
        if not side.size:
            side_supports.append(0.0)
            continue
        delta = side[:, :3].astype(np.int32) - np.asarray(color, dtype=np.int32)
        side_supports.append(float(np.mean(np.sqrt(np.sum(delta ** 2, axis=1)) <= 48)))
    return color if sum(value >= 0.65 for value in side_supports) >= 3 else None


def _remove_uniform_background(
    image: Image.Image,
    background: tuple[int, int, int],
) -> tuple[Image.Image, int]:
    """Chroma-key a studio backdrop and decontaminate semi-transparent edges."""
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    result = Image.new("RGBA", rgba.size)
    bg = np.asarray(background, dtype=np.int32)
    removed = 0
    # Each pixel is independent. Bound scratch arrays without shrinking the image.
    rows = max(1, 262144 // rgba.width)
    for y in range(0, rgba.height, rows):
        tile = rgba.crop((0, y, rgba.width, min(y + rows, rgba.height)))
        pixels = np.array(tile)
        delta = pixels[..., :3].astype(np.int32) - bg
        squared = np.einsum("ijk,ijk->ij", delta, delta)
        alpha = pixels[..., 3]
        before = np.count_nonzero(alpha > 16)
        # Distance <= 4 is transparent, >= 20 is unchanged for opaque pixels.
        pixels[squared <= 16] = 0
        blend = (squared > 16) & ((squared < 400) | (alpha < 255))
        if blend.any():
            edge = pixels[blend]
            feather = np.clip((np.sqrt(squared[blend].astype(np.float64)) - 4) / 16, 0, 1)
            edge[:, 3] = np.rint(edge[:, 3] * feather)
            fraction = edge[:, 3:4].astype(np.float64) / 255
            rgb = (edge[:, :3] - (1 - fraction) * bg) / np.maximum(fraction, 1e-4)
            edge[:, :3] = np.clip(np.rint(rgb), 0, 255).astype(np.uint8)
            edge[edge[:, 3] == 0] = 0
            pixels[blend] = edge
        removed += before - np.count_nonzero(alpha > 16)
        result.paste(Image.fromarray(pixels), (0, y))
    return result, int(removed)


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name, "").strip().lower()
    if not value:
        return default
    return value in {"1", "true", "yes", "on"}


def _cutout_model_name() -> str:
    return (
        os.getenv("PRODUCT_CUTOUT_MODEL", "isnet-general-use").strip()
        or "isnet-general-use"
    )


def _cutout_max_edge() -> int:
    """Maximum input edge used for segmentation; zero disables downscaling."""
    raw = os.getenv("PRODUCT_CUTOUT_MAX_EDGE", "1024").strip()
    try:
        value = int(raw)
    except ValueError:
        return 1024
    if value <= 0:
        return 0
    return max(512, min(4096, value))


def _segmentation_input(image: Image.Image) -> Image.Image:
    max_edge = _cutout_max_edge()
    if not max_edge or max(image.size) <= max_edge:
        return image
    resized = image.copy()
    resized.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    return resized


def _product_session(new_session):
    global _REMBG_MODEL, _REMBG_REQUESTED, _REMBG_SESSION
    requested = _cutout_model_name()
    with _REMBG_INIT_LOCK:
        # Remember which configuration selected the fallback, not just its name.
        if _REMBG_SESSION is not None and _REMBG_REQUESTED == requested:
            return _REMBG_SESSION
        last_error = None
        for model in dict.fromkeys((requested, "isnet-general-use", "u2net")):
            started = time.perf_counter()
            try:
                session = new_session(model)
            except Exception as error:
                last_error = error
                _LOG.warning("cutout model=%s load_failed=%s", model, type(error).__name__)
                continue
            _REMBG_SESSION = session
            _REMBG_MODEL = model
            _REMBG_REQUESTED = requested
            _LOG.info("cutout model=%s load_ms=%.0f", model, (time.perf_counter() - started) * 1000)
            return session
        raise RuntimeError("无法加载商品抠图模型。") from last_error


def preload_product_model() -> None:
    """Use the same initialization path as uploads, without blocking API startup."""
    try:
        from rembg import new_session
        _product_session(new_session)
    except Exception:
        _LOG.exception("cutout preload failed; the next upload can retry")


def _run_rembg(image: Image.Image) -> Image.Image:
    try:
        from rembg import new_session, remove
    except ImportError as error:
        raise RuntimeError("普通照片需要安装 rembg[cpu]。") from error
    session = _product_session(new_session)
    with _REMBG_INFERENCE:
        return _segment_product(image, session, remove)


def _segment_product(image, session, remove) -> Image.Image:
    def remove_once(*, alpha_matting: bool, post_process_mask: bool,
                    vitmatte: bool = False) -> Image.Image:
        return remove(
            image,
            session=session,
            alpha_matting=alpha_matting,
            alpha_matting_foreground_threshold=240,
            alpha_matting_background_threshold=10,
            alpha_matting_erode_size=8,
            post_process_mask=post_process_mask,
            vitmatte=vitmatte,
            decontaminate=True,
        ).convert("RGBA")

    if _env_flag("PRODUCT_VITMATTE", False):
        return remove_once(
            alpha_matting=False,
            post_process_mask=False,
            vitmatte=True,
        )
    # A second matting pass is extremely slow on CPU when Numba JIT is
    # unavailable. ISNet's alpha plus post-processing and a small final blur
    # are fast enough for interactive upload; users can opt into heavier
    # matting for transparent/hairy products.
    mode = matting_mode("PRODUCT_ALPHA_MATTING", "off")
    if mode == "always":
        return remove_once(alpha_matting=True, post_process_mask=False)
    fast = remove_once(
        alpha_matting=False,
        post_process_mask=mode == "off",
    )
    if mode == "off":
        return fast
    needs_refinement, _ = needs_alpha_refinement(fast)
    if not needs_refinement:
        return fast
    return remove_once(alpha_matting=True, post_process_mask=False)


def cutout(source, target, alpha_target=None, *, timings=None):
    """Use genuine cutouts, but rembg images whose transparency is only a margin."""
    last = time.perf_counter()

    def mark(stage):
        nonlocal last
        now = time.perf_counter()
        if timings is not None:
            timings[stage] = round((now - last) * 1000)
        last = now

    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGBA")
    mark("decode")

    removed_background = _needs_background_removal(image)
    if removed_background:
        background = _detect_border_background(image)
        mark("detect")
        keyed = None
        if background is not None:
            keyed, removed = _remove_uniform_background(image, background)
            mark("key")
            # Near-white products can otherwise disappear into a white background.
            if (removed < max(32, round(image.width * image.height * 0.01))
                    or keyed.getchannel("A").getextrema()[1] < 128):
                keyed = None
        if keyed is not None:
            image = keyed
        else:
            original_size = image.size
            image = _run_rembg(_segmentation_input(image))
            mark("segment")
            if image.size != original_size:
                image = image.resize(original_size, Image.Resampling.LANCZOS)
    mark("resize_or_alpha")
    bounds = image.getchannel("A").getbbox()
    if not bounds:
        raise RuntimeError("未识别到商品主体，请换一张主体清晰的图片。")
    if alpha_target is not None:
        target_alpha = Path(alpha_target)
        target_alpha.parent.mkdir(parents=True, exist_ok=True)
        image.save(target_alpha, compress_level=2)
        mark("editor_png")
    image = image.crop(bounds)
    if removed_background:
        image = _soften_alpha_edges(image)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, compress_level=3)
    mark("output_png")
    return image


def render(product, layout, title, subtitle, footer):
    poster = Image.new("RGBA", CANVAS, "#faf6f3")
    left, top, right, bottom = layout["product_rect"]
    product = product.resize((right - left, bottom - top), Image.Resampling.LANCZOS)
    shadow = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    silhouette = Image.new("RGBA", product.size, (74, 46, 57, 0))
    silhouette.putalpha(product.getchannel("A").point(lambda value: round(value * 0.20)))
    shadow.alpha_composite(silhouette, (left + 24, top + 30))
    poster = Image.alpha_composite(poster, shadow.filter(ImageFilter.GaussianBlur(25)))
    poster.alpha_composite(product, (left, top))
    draw = ImageDraw.Draw(poster)
    draw.text(layout["title_rect"][:2], title, font=layout["title_font"], fill="#3d3037")
    draw.text(layout["subtitle_rect"][:2], subtitle, font=layout["subtitle_font"], fill="#7b6671")
    draw.line((140, 1190, 940, 1190), fill="#d8c7cf", width=2)
    footer_font, footer_size = fit_text(footer, 800, 50, 32)
    draw.text(((CANVAS[0] - footer_size[0]) // 2, 1225), footer, font=footer_font, fill="#7b6671")
    return poster.convert("RGB")


def main():
    parser = argparse.ArgumentParser(description="从商品图自动抠图并生成海报")
    parser.add_argument("--input", type=Path, default=ROOT / "assets" / "product.png")
    parser.add_argument("--title", default="一抹柔粉")
    parser.add_argument("--subtitle", default="把喜欢的颜色，带进每一天")
    parser.add_argument("--footer", default="粉色随行杯 · 产品展示")
    parser.add_argument("--style", default="minimal", help="风格标签：minimal、fresh、business 等")
    parser.add_argument("--desktop", action="store_true", help="同时保存到桌面海报生成图文件夹")
    args = parser.parse_args()
    source = args.input.resolve()
    if not source.is_file():
        parser.error(f"找不到商品图：{source}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    product = cutout(source, OUTPUT_DIR / f"{source.stem}_cutout.png")
    product_features = extract_product_features(product)
    templates = load_templates()
    candidates = [make_candidate(template, product, args.title, args.subtitle, args.style) for template in templates]
    best = max(candidates, key=lambda item: item["score"])
    poster = render(product, best, args.title, args.subtitle, args.footer)
    poster_path = OUTPUT_DIR / f"poster_{source.stem}.png"
    report_path = OUTPUT_DIR / f"poster_{source.stem}_layout.json"
    poster.save(poster_path)
    report = {
        "source": str(source), "style": args.style, "product_features": product_features,
        "selected_template": best["name"], "selected_template_name": best["template_name"],
        "candidates": [
            {"name": item["name"], "score": item["score"], "score_parts": item["score_parts"]}
            for item in candidates
        ],
        "final_layout": {
            "product_rect": best["product_rect"], "title_rect": best["title_rect"],
            "subtitle_rect": best["subtitle_rect"],
        },
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"读取模板：{len(templates)} 个")
    print(f"商品特征：{product_features}")
    print(f"选择模板：{best['template_name']}（{best['name']}），得分：{best['score']}")
    print(f"海报：{poster_path}")
    print(f"布局报告：{report_path}")
    if args.desktop:
        destination_dir = Path.home() / "Desktop" / "海报生成图"
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / poster_path.name
        shutil.copy2(poster_path, destination)
        print(f"桌面副本：{destination}")


if __name__ == "__main__":
    main()
