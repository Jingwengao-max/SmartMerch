"""商品照片 → 自动抠图 → 模板库评分选优 → PNG 海报。"""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np

# rembg -> pymatting imports numba while the module is initialized. Python
# 3.14's pythoncore installation cannot create numba's source locator cache,
# so the compatibility flag must be set before any indirect numba import.
if sys.version_info >= (3, 14):
    os.environ.setdefault("NUMBA_DISABLE_JIT", "1")

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from cutout_refinement import (
    alpha_profile,
    matting_mode,
    needs_alpha_refinement,
    soften_alpha_edges as _soften_alpha_edges,
    solidify_foreground_interior,
)
from layout_engine import CANVAS, extract_product_features, fit_text, load_templates, make_candidate

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
_REMBG_SESSION = None
_REMBG_MODEL = ""


def _alpha_bbox_coverage(image: Image.Image) -> float:
    alpha = image.getchannel("A")
    bounds = alpha.getbbox()
    if not bounds:
        return 0.0
    cropped = alpha.crop(bounds)
    visible = sum(1 for value in cropped.get_flattened_data() if value > 16)
    return visible / max(1, cropped.width * cropped.height)


def _needs_background_removal(image: Image.Image) -> bool:
    """Reject transparent margins around an otherwise uncut rectangular image."""
    if image.getchannel("A").getextrema()[0] >= 250:
        return True
    profile = alpha_profile(image)
    # A large population of partial-alpha pixels is characteristic of a
    # deliberate glass / translucent cutout. Running rembg again is both slow
    # and likely to erase the object's interior.
    if profile["visiblePixels"] and profile["partialRatio"] >= 0.015:
        return False
    return _alpha_bbox_coverage(image) > 0.94


def _detect_border_background(image: Image.Image) -> tuple[int, int, int] | None:
    """Detect a uniform studio backdrop from the four outer strips."""
    rgba = image.convert("RGBA")
    pixels = np.asarray(rgba, dtype=np.uint8)
    height, width = pixels.shape[:2]
    band = max(3, round(min(width, height) * 0.035))
    sides = (
        pixels[:band, :],
        pixels[height - band:, :],
        pixels[:, :band],
        pixels[:, width - band:],
    )
    visible_sides = [side[side[..., 3] > 16] for side in sides]
    visible = [side for side in visible_sides if side.size]
    if not visible:
        return None
    samples = np.concatenate(visible, axis=0)
    if samples.shape[0] / max(1, sum(side.shape[0] * side.shape[1] for side in sides)) < 0.65:
        return None
    quantized = samples[:, :3] // 8
    colors, counts = np.unique(quantized, axis=0, return_counts=True)
    dominant = colors[int(np.argmax(counts))]
    in_bin = np.all(quantized == dominant, axis=1)
    color = tuple(
        int(round(value))
        for value in np.median(samples[in_bin, :3], axis=0)
    )
    if np.mean(in_bin) < 0.78:
        return None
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
    """Remove only backdrop connected to the border, preserving near-white objects."""
    from scipy import ndimage

    rgba = image.convert("RGBA")
    pixels = np.asarray(rgba, dtype=np.uint8).copy()
    rgb = pixels[..., :3].astype(np.int32)
    background_array = np.asarray(background, dtype=np.int32)
    distance = np.sqrt(np.sum((rgb - background_array) ** 2, axis=-1))
    original_alpha = pixels[..., 3].astype(np.float32)

    # Near-white products can be only a few RGB levels away from a white
    # backdrop. A global colour threshold therefore punches holes in the
    # product. Restrict removal to the backdrop component connected to the
    # canvas border and use a narrow, lower-distance transition.
    core_distance = 6.0
    soft_distance = 30.0
    core = distance <= core_distance
    labels, count = ndimage.label(
        core,
        structure=np.ones((3, 3), dtype=np.uint8),
    )
    if count:
        border_labels = set(
            int(value)
            for value in np.unique(np.concatenate((
                labels[0, :],
                labels[-1, :],
                labels[:, 0],
                labels[:, -1],
            )))
            if value
        )
        connected_core = np.isin(labels, list(border_labels))
    else:
        connected_core = np.zeros(distance.shape, dtype=bool)
    backdrop = ndimage.binary_propagation(
        connected_core,
        mask=distance <= soft_distance,
    )
    feather = np.where(
        backdrop,
        np.clip(
            (distance - core_distance) / (soft_distance - core_distance),
            0.0,
            1.0,
        ),
        1.0,
    )
    next_alpha = np.rint(original_alpha * feather)
    alpha_fraction = (next_alpha / 255.0)[..., None]
    source_rgb = pixels[..., :3].astype(np.float32)
    safe_alpha = np.maximum(alpha_fraction, 1e-4)
    foreground = (
        source_rgb - (1.0 - alpha_fraction) * background_array.astype(np.float32)
    ) / safe_alpha
    pixels[..., :3] = np.where(
        next_alpha[..., None] > 0,
        np.clip(np.rint(foreground), 0, 255),
        0,
    ).astype(np.uint8)
    pixels[..., 3] = next_alpha.astype(np.uint8)
    removed = int(np.count_nonzero(original_alpha > 16) - np.count_nonzero(next_alpha > 16))
    return Image.fromarray(pixels, "RGBA"), removed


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


def _rembg_model_cached(model: str) -> bool:
    try:
        from rembg.sessions import sessions_class
    except ImportError:
        return False
    session_class = next(
        (item for item in sessions_class if item.name() == model),
        None,
    )
    if session_class is None:
        return False
    return session_class.resolve_existing(f"{model}.onnx") is not None


def _run_rembg(image: Image.Image) -> Image.Image:
    global _REMBG_MODEL, _REMBG_SESSION
    try:
        from rembg import new_session, remove
    except ImportError as error:
        raise RuntimeError(
            "普通照片需要安装自动抠图依赖：py -m pip install \"rembg[cpu]\""
        ) from error
    requested = _cutout_model_name()
    candidates = list(dict.fromkeys([
        requested,
        "isnet-general-use",
        "u2net",
    ]))
    if _REMBG_SESSION is None or _REMBG_MODEL != requested:
        _REMBG_SESSION = None
        last_error: Exception | None = None
        for model in candidates:
            if _rembg_model_cached(model):
                print(f"正在加载本地抠图模型：{model}", flush=True)
            else:
                print(
                    f"首次使用抠图模型 {model}，正在下载并加载……",
                    flush=True,
                )
            try:
                _REMBG_SESSION = new_session(model)
                _REMBG_MODEL = model
                break
            except Exception as error:
                last_error = error
        if _REMBG_SESSION is None:
            raise RuntimeError("无法加载商品抠图模型。") from last_error
    def remove_once(*, alpha_matting: bool, post_process_mask: bool,
                    vitmatte: bool = False) -> Image.Image:
        return remove(
            image,
            session=_REMBG_SESSION,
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


def segment_product(image: Image.Image) -> Image.Image:
    """Run a fresh product segmentation pass without cropping the canvas."""
    return _run_rembg(image)


def cutout(source, target, alpha_target=None):
    """Use genuine cutouts, but rembg images whose transparency is only a margin."""
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGBA")
    original = image.copy()
    removed_background = _needs_background_removal(image)
    if removed_background:
        background = _detect_border_background(image)
        keyed = None
        if background is not None:
            keyed, removed = _remove_uniform_background(image, background)
            if removed < max(32, round(image.width * image.height * 0.01)):
                keyed = None
        if keyed is not None:
            image = keyed
        else:
            original_size = image.size
            image = _run_rembg(_segmentation_input(image))
            if image.size != original_size:
                image = image.resize(original_size, Image.Resampling.LANCZOS)
    # Preserve the real source RGB for any interior pixels whose alpha was
    # weakened by segmentation or chroma keying.
    image = solidify_foreground_interior(image, original)
    bounds = image.getchannel("A").getbbox()
    if not bounds:
        raise RuntimeError("未识别到商品主体，请换一张主体清晰的图片。")
    if alpha_target is not None:
        target_alpha = Path(alpha_target)
        target_alpha.parent.mkdir(parents=True, exist_ok=True)
        image.save(target_alpha)
    image = image.crop(bounds)
    if removed_background:
        image = _soften_alpha_edges(image)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target)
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
