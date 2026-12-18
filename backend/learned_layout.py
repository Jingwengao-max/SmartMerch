"""Instantiate editable posters from the learned bakery editorial layout."""

from __future__ import annotations

import colorsys
import json
import math
import re
import statistics
import textwrap
from itertools import combinations
from pathlib import Path
from typing import Any

import jieba
from PIL import Image, ImageDraw, ImageFilter

from layout_engine import CANVAS, load_font
from style_specs import get_style_spec
from text_box import fit_text_to_box
from title_font_selector import TITLE_ROLES, choose_body_font


ROOT = Path(__file__).resolve().parent
MODEL_PATH = ROOT / "models" / "bakery_editorial_layout.json"

# 风格 → 版式模型文件列表。一个风格可以有多套版式（例如 4 张参考图各自不同）。
STYLE_MODELS = {
    "editorial": ["bakery_editorial_layout.json"],
    "style2": [f"style2_layout_{index}.json" for index in range(1, 5)],
    "retro": ["retro_layout.json"],
}
# 兼容旧调用：只取该风格的第一套版式。
MODEL_FILES = {key: files[0] for key, files in STYLE_MODELS.items()}


def load_model(path: Path = MODEL_PATH) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"版式模型不存在，请先运行 python train_layout_model.py：{path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_models_for(style: str = "editorial") -> list[dict[str, Any]]:
    """按风格加载全部版式模型；未知风格直接报错，避免静默回退。"""
    filenames = STYLE_MODELS.get(style)
    if not filenames:
        raise ValueError(f"未知风格：{style}")
    return [load_model(ROOT / "models" / filename) for filename in filenames]


def load_model_for(style: str = "editorial") -> dict[str, Any]:
    """取该风格的第一套版式（兼容旧调用）。"""
    return load_models_for(style)[0]


def _region(model: dict[str, Any], name: str) -> tuple[int, int, int, int]:
    x, y, width, height = model["regions"][name]
    return round(x * CANVAS[0]), round(y * CANVAS[1]), round(width * CANVAS[0]), round(height * CANVAS[1])


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#" + "".join(f"{max(0, min(255, value)):02x}" for value in rgb)


def adaptive_palette(mean_rgb: tuple[int, int, int], paper: str = "#faf5ed") -> dict[str, str]:
    r, g, b = (value / 255 for value in mean_rgb)
    h, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    saturation = max(0.42, min(0.68, saturation * 1.25))
    accent = colorsys.hls_to_rgb(h, max(0.32, min(0.55, lightness * 0.82)), saturation)
    soft = colorsys.hls_to_rgb(h, 0.82, min(0.42, saturation * 0.55))
    dark = colorsys.hls_to_rgb(h, 0.24, min(0.48, saturation * 0.65))
    return {
        "accent": _hex(tuple(round(value * 255) for value in accent)),
        "soft": _hex(tuple(round(value * 255) for value in soft)),
        "dark": _hex(tuple(round(value * 255) for value in dark)),
        "paper": paper,
    }


def retro_palette(mean_rgb: tuple[int, int, int]) -> dict[str, str]:
    """保留复古明度关系，同时让主色相跟随商品。"""
    red, green, blue = (value / 255 for value in mean_rgb)
    hue, _, saturation = colorsys.rgb_to_hls(red, green, blue)
    saturation = max(0.38, min(0.72, saturation * 1.08))
    accent_rgb = colorsys.hls_to_rgb(hue, 0.43, saturation)
    soft_rgb = colorsys.hls_to_rgb(hue, 0.60, min(0.82, saturation + 0.10))
    dark_rgb = colorsys.hls_to_rgb(hue, 0.20, min(0.62, saturation * 0.86))
    accent = tuple(round(value * 255) for value in accent_rgb)
    cream = (247, 240, 223)
    paper = tuple(round(cream[index] * 0.94 + accent[index] * 0.06) for index in range(3))
    return {
        "paper": _hex(paper),
        "soft": _hex(tuple(round(value * 255) for value in soft_rgb)),
        "accent": _hex(accent),
        "dark": _hex(tuple(round(value * 255) for value in dark_rgb)),
    }
def _product_doodle(product: Image.Image, color: str, size: tuple[int, int]) -> Image.Image:
    """Convert the uploaded product silhouette into a compact line drawing."""
    alpha = product.convert("RGBA").getchannel("A")
    bounds = alpha.getbbox()
    if bounds:
        alpha = alpha.crop(bounds)
    alpha.thumbnail(size, Image.Resampling.LANCZOS)
    edge = alpha.filter(ImageFilter.FIND_EDGES).filter(ImageFilter.MaxFilter(5))
    edge = edge.point(lambda value: 220 if value > 24 else 0)
    doodle = Image.new("RGBA", edge.size, color)
    doodle.putalpha(edge)
    return doodle


def build_style_background(target: Path, palette: dict[str, str], product: Image.Image | None = None,
                           model: dict[str, Any] | None = None,
                           style_key: str = "editorial",
                           variant_index: int | None = None) -> None:
    """按风格模型的开关绘制背景；位置全部来自模型里归一化的 regions。"""
    model = model or load_model_for(style_key)
    style = model.get("style", {})
    spec = get_style_spec(style_key, variant_index)
    layout = spec.get("layout") or {}
    width, height = CANVAS
    image = Image.new("RGB", CANVAS, palette["paper"])
    draw = ImageDraw.Draw(image)
    soft = palette["soft"]
    accent = palette["accent"]
    haze = (spec.get("background") or {}).get("haze")
    if haze:
        haze_color = _resolve_color(str(haze.get("color", "accent")), palette)
        haze_rgb = _rgb_tuple(haze_color)
        haze_alpha = round(float(haze.get("opacity", 0.14)) * 255)
        haze_top = round(CANVAS[1] * float(haze.get("from", 0.5)))
        haze_bottom = round(CANVAS[1] * float(haze.get("to", 0.8)))
        band = Image.new("RGBA", image.size, (0, 0, 0, 0))
        ImageDraw.Draw(band).rounded_rectangle(
            (-80, haze_top, width + 80, haze_bottom),
            radius=max(20, (haze_bottom - haze_top) // 2),
            fill=(*haze_rgb, haze_alpha),
        )
        band = band.filter(ImageFilter.GaussianBlur(int(haze.get("blur", 80))))
        image = Image.alpha_composite(image.convert("RGBA"), band).convert("RGB")
        draw = ImageDraw.Draw(image)
    organic = bool(style.get("organicBackdrop", True))

    if style_key == "retro":
        # 复古食品杂志：标题色带、商品轮廓纹样、斜切橙色版块与粗箭头。
        draw.rectangle((58, 82, width - 58, 270), fill=palette["dark"])
        draw.polygon(
            [(0, round(height * 0.70)), (width, round(height * 0.49)), (width, height), (0, height)],
            fill=palette["soft"],
        )
        draw.line((0, round(height * 0.70), width, round(height * 0.49)), fill=palette["dark"], width=4)
        if product is not None:
            motif = _product_doodle(product, palette["accent"], (145, 105))
            for row, y in enumerate((310, 440, 570, 700)):
                for column in range(4):
                    x = 70 + column * 265 + (row % 2) * 70
                    if x + motif.width >= width - 30:
                        continue
                    stamp = motif.rotate((-8, 5, -4, 8)[column], expand=True, resample=Image.Resampling.BICUBIC)
                    faded = stamp.copy()
                    faded.putalpha(faded.getchannel("A").point(lambda value: round(value * 0.58)))
                    image.paste(faded, (x, y), faded)
        arrow_x = width - 120
        arrow_top, arrow_bottom = round(height * 0.62), round(height * 0.78)
        draw.line((arrow_x, arrow_top, arrow_x, arrow_bottom), fill=palette["dark"], width=24)
        draw.line((arrow_x, arrow_bottom, arrow_x - 46, arrow_bottom - 48), fill=palette["dark"], width=24)
        draw.line((arrow_x, arrow_bottom, arrow_x + 46, arrow_bottom - 48), fill=palette["dark"], width=24)
        if product is not None:
            arrow_doodle = _product_doodle(product, palette["dark"], (150, 110)).rotate(
                -6, expand=True, resample=Image.Resampling.BICUBIC,
            )
            doodle_x = round(arrow_x - arrow_doodle.width / 2)
            doodle_y = arrow_bottom + 28
            image.paste(arrow_doodle, (doodle_x, doodle_y), arrow_doodle)
    # The organic product backdrop and scalloped footer are the two strongest
    # non-textual patterns shared by all four references.
    if organic:
        points = []
        cx, cy, rx, ry = width * 0.52, height * 0.63, width * 0.42, height * 0.25
        for index in range(96):
            angle = index / 96 * math.tau
            wobble = 1 + 0.055 * math.sin(angle * 5) + 0.035 * math.cos(angle * 3)
            points.append((cx + math.cos(angle) * rx * wobble, cy + math.sin(angle) * ry * wobble))
        draw.polygon(points, fill=soft)

    if product is not None and style.get("productShadow"):
        px, py, pw, ph = _product_rect(
            model, product.size,
            float(layout.get("productMinLeft", 0.0)),
            float(layout.get("productScale", 1.0)),
            float(layout.get("productShrink", 1.0)),
            float(layout.get("productMinTop", 0.0)),
        )
        shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow)
        shadow_w = pw * 0.82
        shadow_h = max(18, int(ph * 0.07))
        center_x = px + pw / 2
        bottom = py + ph - shadow_h * 0.25
        shadow_draw.ellipse(
            (center_x - shadow_w / 2, bottom - shadow_h / 2,
             center_x + shadow_w / 2, bottom + shadow_h / 2),
            fill=(30, 25, 20, 65),
        )
        shadow = shadow.filter(ImageFilter.GaussianBlur(26))
        image = Image.alpha_composite(image.convert("RGBA"), shadow).convert("RGB")
        draw = ImageDraw.Draw(image)

    regions = model.get("regions", {})
    badge_cx = badge_cy = 0
    if "badge" in regions:
        badge_x, badge_y, badge_width, badge_height = _region(model, "badge")
        badge_cx = badge_x + badge_width // 2
        badge_cy = badge_y + badge_height // 2
        badge_base = min(badge_width, badge_height) / 2
        if style.get("badgeShape", "star") == "circle":
            radius_value = round(badge_base)
            draw.ellipse(
                (badge_cx - radius_value, badge_cy - radius_value,
                 badge_cx + radius_value, badge_cy + radius_value),
                fill=accent,
            )
        else:
            badge_points = []
            for index in range(32):
                angle = index / 32 * math.tau
                radius_value = badge_base * (1.18 if index % 2 == 0 else 0.95)
                badge_points.append((
                    badge_cx + math.cos(angle) * radius_value,
                    badge_cy + math.sin(angle) * radius_value,
                ))
            draw.polygon(badge_points, fill=accent)

    if "footer" in regions:
        _, footer_top, _, _ = _region(model, "footer")
        if style.get("footerScallop", True):
            draw.rectangle((0, footer_top + 12, width, height), fill=soft)
            radius = 12
            for x in range(-radius, width + radius, radius * 2):
                draw.ellipse((x, footer_top, x + radius * 2, footer_top + radius * 2), fill=soft)
        else:
            draw.rectangle((0, footer_top, width, height), fill=soft)
            draw.line((70, footer_top, width - 70, footer_top), fill=accent, width=2)

    if organic:
        for x, y in ((86, 430), (930, 270), (902, 1050), (110, 850)):
            draw.line((x - 12, y, x + 12, y), fill=accent, width=3)
            draw.line((x, y - 12, x, y + 12), fill=accent, width=3)
    # Reference posters frame the launch label with two restrained rules.
    if "launch" in regions:
        launch_x, launch_y, launch_width, launch_height = _region(model, "launch")
        rule_inset = 24
        draw.line(
            (launch_x + rule_inset, launch_y + 5, launch_x + launch_width - rule_inset, launch_y + 5),
            fill=palette["dark"], width=2,
        )
        draw.line(
            (
                launch_x + rule_inset, launch_y + launch_height - 7,
                launch_x + launch_width - rule_inset, launch_y + launch_height - 7,
            ),
            fill=palette["dark"], width=2,
        )
    if product is not None and style.get("productDoodle", True) and "badge" in regions:
        doodle = _product_doodle(product, accent, (118, 118)).rotate(
            -8, expand=True, resample=Image.Resampling.BICUBIC
        )
        doodle_x = min(width - doodle.width - 40, badge_cx + 60)
        doodle_y = max(40, badge_cy - doodle.height - 80)
        image.paste(doodle, (doodle_x, doodle_y), doodle)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, quality=94)


def _text_element(element_id: str, role: str, content: str, rect: tuple[int, int, int, int],
                  font_size: int, color: str, z_index: int = 3, weight: int = 700,
                  align: str = "left", vertical_align: str = "top") -> dict[str, Any]:
    x, y, width, height = rect
    return {
        "id": element_id, "type": "text", "role": role, "content": content,
        "sourceContent": content, "autoReflow": True,
        "preferredFontSize": font_size,
        "preferredLineHeight": round(font_size * 1.18),
        "preferredLetterSpacing": 0.0,
        "x": x, "y": y, "width": width, "height": height,
        "fontSize": font_size, "fontWeight": weight, "color": color,
        "textAlign": align, "verticalAlign": vertical_align, "rotation": 0, "zIndex": z_index,
    }


def _single_line_font_size(text: str, max_width: int, start: int, minimum: int,
                           weight: int = 700) -> int:
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    for size in range(start, minimum - 1, -2):
        box = probe.textbbox((0, 0), text, font=load_font(size, weight), stroke_width=1)
        if box[2] - box[0] <= max_width:
            return size
    return minimum


def _wrap_copy(text: str, width: int, max_lines: int = 4) -> str:
    lines: list[str] = []
    for source_line in text.splitlines() or [text]:
        lines.extend(textwrap.wrap(source_line.strip(), width=width) or [""])
    return "\n".join(lines[:max_lines])


def _wrap_pixels(text: str, font, max_width: int, max_lines: int = 8) -> str:
    """按像素宽度折行，保证文字不会超出浮窗。"""
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines: list[str] = []
    for paragraph in text.splitlines() or [text]:
        current = ""
        for character in paragraph:
            trial = current + character
            if probe.textlength(trial, font=font) <= max_width or not current:
                current = trial
            else:
                lines.append(current)
                current = character
        if current:
            lines.append(current)
    return "\n".join(lines[:max_lines])


def _symmetric_rects(rects: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """把一组卖点框改成关于画布中心轴对称、间距相等。"""
    count = len(rects)
    if count < 2:
        return rects
    xs = [rect[0] for rect in rects]
    ys = [rect[1] for rect in rects]
    if len(set(ys)) == 1:
        width = max(rect[2] for rect in rects)
        height = max(rect[3] for rect in rects)
        gaps = [rects[i + 1][0] - (rects[i][0] + rects[i][2]) for i in range(count - 1)]
        gap = round(statistics.median(gaps)) if gaps else 0
        total = count * width + (count - 1) * gap
        start = round((CANVAS[0] - total) / 2)
        return [(start + i * (width + gap), ys[0], width, height) for i in range(count)]
    if len(set(xs)) == 1:
        width = max(rect[2] for rect in rects)
        height = max(rect[3] for rect in rects)
        gaps = [rects[i + 1][1] - (rects[i][1] + rects[i][3]) for i in range(count - 1)]
        gap = round(statistics.median(gaps)) if gaps else 0
        total = count * height + (count - 1) * gap
        start = round((CANVAS[1] - total) / 2)
        return [(xs[0], start + i * (height + gap), width, height) for i in range(count)]
    return rects


def _apply_pad(rect: tuple[int, int, int, int], pad) -> tuple[int, int, int, int]:
    if not pad:
        return rect
    left, top, right, bottom = (int(value) for value in pad)
    x, y, width, height = rect
    return (
        x + left, y + top,
        max(1, width - left - right), max(1, height - top - bottom),
    )


def _resolve_color(value: str, palette: dict[str, str]) -> str:
    if value == "accent-dark":
        return _darken(palette.get("accent", "#2b2723"), 0.12)
    return palette.get(value, value)


def _rgb_tuple(color: str) -> tuple[int, int, int]:
    return tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))


def _hex_color(rgb) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(value))) for value in rgb)


def _blend(color: str, target: tuple[int, int, int], amount: float) -> str:
    source = _rgb_tuple(color)
    return _hex_color(tuple(
        source[index] + (target[index] - source[index]) * amount for index in range(3)
    ))


def _desaturate(color: str, amount: float = 0.55) -> str:
    red, green, blue = _rgb_tuple(color)
    gray = round(0.299 * red + 0.587 * green + 0.114 * blue)
    return _blend(color, (gray, gray, gray), amount)


def _darken(color: str, amount: float = 0.22) -> str:
    return _blend(color, (0, 0, 0), amount)


def _product_rect(model: dict[str, Any], product_size: tuple[int, int],
                  min_left_ratio: float = 0.0,
                  scale: float = 1.0,
                  shrink: float = 1.0,
                  min_top_ratio: float = 0.0) -> tuple[int, int, int, int]:
    px, py, pw, ph = _region(model, "product")
    min_left = round(CANVAS[0] * min_left_ratio)
    if min_left > px:
        # 商品整体限制在中轴线右侧，必要时等比缩小。
        px = min_left
        pw = max(1, CANVAS[0] - min_left)
    min_top = round(CANVAS[1] * min_top_ratio)
    if min_top > py:
        bottom = py + ph
        py = min_top
        ph = max(1, bottom - py)
    source_ratio = product_size[0] / max(1, product_size[1])
    target_ratio = pw / ph
    if source_ratio > target_ratio:
        render_w, render_h = pw, round(pw / source_ratio)
    else:
        render_h, render_w = ph, round(ph * source_ratio)
    if scale != 1.0:
        render_w = round(render_w * scale)
        render_h = round(render_h * scale)
    left = px + (pw - render_w) // 2
    top = py + (ph - render_h) // 2
    if shrink != 1.0:
        shrunk_w = round(render_w * shrink)
        shrunk_h = round(render_h * shrink)
        # 右下角固定，只收左上角。
        left += render_w - shrunk_w
        top += render_h - shrunk_h
        render_w, render_h = shrunk_w, shrunk_h
    left = max(0, min(CANVAS[0] - render_w, left))
    top = max(0, min(CANVAS[1] - render_h, top))
    return (left, top, render_w, render_h)


def _contained_rect(region: tuple[int, int, int, int],
                    source_size: tuple[int, int]) -> tuple[int, int, int, int]:
    """Fit an image inside a region without changing its aspect ratio."""
    x, y, width, height = region
    source_ratio = source_size[0] / max(1, source_size[1])
    target_ratio = width / max(1, height)
    if source_ratio > target_ratio:
        render_width, render_height = width, round(width / source_ratio)
    else:
        render_height, render_width = height, round(height * source_ratio)
    left = x + (width - render_width) // 2
    top = y + (height - render_height) // 2
    return (left, top, render_width, render_height)


def _partition(tokens: list[str], parts: int) -> list[list[str]]:
    """把 tokens 连续切成 parts 段，使最长一段的字符数最小。"""
    count = len(tokens)
    parts = max(1, min(parts, count))
    prefix = [0]
    for token in tokens:
        prefix.append(prefix[-1] + len(token))
    inf = float("inf")
    dp = [[inf] * (parts + 1) for _ in range(count + 1)]
    cut = [[0] * (parts + 1) for _ in range(count + 1)]
    dp[0][0] = 0
    for part in range(1, parts + 1):
        for end in range(1, count + 1):
            for start in range(part - 1, end):
                value = max(dp[start][part - 1], prefix[end] - prefix[start])
                if value < dp[end][part]:
                    dp[end][part] = value
                    cut[end][part] = start
    groups: list[list[str]] = []
    end, part = count, parts
    while part > 0:
        start = cut[end][part]
        groups.append(tokens[start:end])
        end, part = start, part - 1
    return groups[::-1]


def _semantic_tokens(text: str) -> tuple[list[str], str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return [], ""
    if re.fullmatch(r"[\x00-\x7f ]+", cleaned):
        return cleaned.split(" "), " "
    return [token for token in jieba.lcut(cleaned) if token.strip()], ""


def _visible_length(text: str) -> int:
    return len(re.sub(r"[\s\W_]+", "", text, flags=re.UNICODE))


def _partition_semantic(tokens: list[str], max_lines: int, separator: str,
                        prefer_fewest_lines: bool = False,
                        max_line_chars: int | None = None) -> list[str]:
    """按语义词块分行，且每一行字数不得少于其下方任意一行。"""
    count = len(tokens)
    if count <= 1:
        return [separator.join(tokens)] if tokens else []

    total = sum(_visible_length(token) for token in tokens)
    target_lines = 1 if total <= 3 else 2 if total <= 5 else 3
    target_lines = min(target_lines, max_lines, count)
    best: tuple[float, int, list[str]] | None = None

    for line_count in range(1, min(max_lines, count) + 1):
        for cuts in combinations(range(1, count), line_count - 1):
            boundaries = (0, *cuts, count)
            groups = [tokens[boundaries[i]:boundaries[i + 1]] for i in range(line_count)]
            lines = [separator.join(group) for group in groups]
            lengths = [_visible_length(line) for line in lines]
            if any(length <= 0 for length in lengths):
                continue
            if max_line_chars is not None and any(length > max_line_chars for length in lengths):
                continue
            # 硬约束：下行字数不能超过上行。
            if any(lengths[index] < lengths[index + 1] for index in range(len(lengths) - 1)):
                continue

            short_line_penalty = sum(
                80 for length in lengths if line_count > 1 and length == 1
            )
            imbalance = (lengths[0] - lengths[-1]) * 3 + sum(
                abs(lengths[index] - lengths[index + 1])
                for index in range(len(lengths) - 1)
            )
            line_count_penalty = (
                line_count * 10_000
                if prefer_fewest_lines
                else abs(line_count - target_lines) * 120
            )
            score = line_count_penalty + imbalance + short_line_penalty
            candidate = (score, line_count, lines)
            if best is None or candidate < best:
                best = candidate

    if best:
        return best[2]

    # Only reachable when a single semantic token exceeds the line limit.
    tokens_per_line = max(1, math.ceil(count / max_lines))
    return [
        separator.join(tokens[index:index + tokens_per_line])
        for index in range(0, count, tokens_per_line)
    ][:max_lines]


def _split_title(text: str, line_count: int = 3,
                 prefer_fewest_lines: bool = False,
                 max_line_chars: int | None = None) -> list[str]:
    """按语义和原始顺序分行，并保证行字数自上而下不增加。"""
    explicit_lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(explicit_lines) > 1:
        # A newline supplied by the author is a hard paragraph break. Automatic
        # wrapping may change, but explicit line breaks must not be merged away.
        return explicit_lines

    tokens, separator = _semantic_tokens(re.sub(r"\s+", " ", text).strip())
    return _partition_semantic(
        tokens, line_count, separator, prefer_fewest_lines, max_line_chars,
    )


def _fit_lines(lines: list[str], rect: tuple[int, int, int, int],
               weight: int, family: str | None) -> tuple[int, int, float]:
    """找出能放进标题框的最大字号；保持正常字距，不用拉伸来填满。"""
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    usable_width = rect[2] * 0.96
    usable_height = rect[3] * 0.96
    for size in range(240, 11, -1):
        font = load_font(size, weight, family)
        widths = [probe.textlength(line, font=font) for line in lines]
        # 行距压到最小（1.0 倍字号），字距保持 0。
        line_height = size
        if max(widths or [0]) <= usable_width and line_height * len(lines) <= usable_height:
            return size, line_height, 0.0
    return 14, round(14 * 1.12), 0.0


def _auto_fit_text(text: str, rect: tuple[int, int, int, int], start: int, minimum: int,
                   weight: int, family: str | None, max_lines: int) -> tuple[str, int, int]:
    """优先保持单行；空间不足时再按词义均衡拆行，最多 max_lines 行。"""
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    explicit_lines = [
        re.sub(r"[ \t]+", " ", line).strip()
        for line in text.splitlines()
        if line.strip()
    ]
    if len(explicit_lines) > 1:
        lines = explicit_lines
        for size in range(start, minimum - 1, -2):
            font = load_font(size, weight, family)
            line_height = round(size * 1.05)
            widths = [probe.textlength(line, font=font) for line in lines]
            if (
                max(widths or [0]) <= rect[2] * 0.96
                and line_height * len(lines) <= rect[3] * 0.96
            ):
                return "\n".join(lines), size, line_height
        return "\n".join(lines), minimum, round(minimum * 1.05)
    cleaned = re.sub(r"[ \t]+", " ", text).strip()
    for line_count in range(1, max(1, max_lines) + 1):
        lines = _split_title(cleaned, line_count)
        for size in range(start, minimum - 1, -2):
            font = load_font(size, weight, family)
            line_height = round(size * 1.05)
            widths = [probe.textlength(line, font=font) for line in lines]
            if max(widths or [0]) <= rect[2] * 0.96 and line_height * len(lines) <= rect[3] * 0.96:
                return "\n".join(lines), size, line_height
    lines = _split_title(cleaned, max(1, max_lines))
    return "\n".join(lines), minimum, round(minimum * 1.05)


def _fit_flow_lines(lines: list[str], rect: tuple[int, int, int, int],
                    start: int, minimum: int, weight: int, family: str | None,
                    max_width: int, max_height: int,
                    line_height_ratio: float = 1.08) -> tuple[int, int]:
    """同时约束文字块的宽度和高度，字号随行数与最长行自动缩放。"""
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    usable_width = min(rect[2], max_width) * 0.96
    low, high = max(1, minimum), max(1, start)
    best_size = max(1, minimum)
    best_line_height = max(1, round(minimum * line_height_ratio))
    while low <= high:
        size = (low + high) // 2
        font = load_font(size, weight, family)
        widths = [probe.textlength(line, font=font) for line in lines]
        line_height = max(1, round(size * line_height_ratio))
        block_height = (len(lines) - 1) * line_height + size
        if max(widths or [0]) <= usable_width and block_height <= max_height:
            best_size = size
            best_line_height = line_height
            low = size + 1
        else:
            high = size - 1
    return best_size, best_line_height


def _title_lines_for_font(
    text: str,
    font,
    max_width: float,
    explicit_lines: list[str] | None = None,
) -> list[str]:
    """Wrap a title by actual pixel width; never apply fixed row counts."""
    if explicit_lines is not None:
        return explicit_lines
    compact = re.sub(r"\s+", "", text)[:9]
    if not compact:
        return []
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines = _wrap_pixels(
        compact,
        font,
        int(max_width),
        max_lines=9,
    ).splitlines()
    if len(lines) <= 1:
        return lines
    characters = list(compact)
    base, extra = divmod(len(characters), len(lines))
    if base <= 0:
        return lines
    counts = [base + (1 if index < extra else 0) for index in range(len(lines))]
    balanced: list[str] = []
    cursor = 0
    for count in counts:
        balanced.append("".join(characters[cursor:cursor + count]))
        cursor += count
    if all(probe.textlength(line, font=font) <= max_width for line in balanced):
        return balanced
    return lines


def layout_fixed_title(text: str, frame_width: int, start: int = 420,
                       minimum: int = 100, weight: int = 900,
                       family: str | None = "hei", max_height: int = 752,
                       line_height_ratio: float = 1.08,
                       two_line_height_ratio: float = 1.18) -> dict[str, Any]:
    """Lay out a title by available frame width without fixed row counts."""
    manual_lines = [
        line.strip() for line in text.splitlines() if line.strip()
    ]
    manual_mode = len(manual_lines) > 1
    compact = re.sub(r"\s+", "", text)[:9]
    if not compact and not manual_mode:
        return {
            "content": "", "lines": [], "fontSize": minimum,
            "lineHeight": 0, "lineSpacings": [], "lineAlignments": [],
        }
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    usable_width = frame_width * 0.96

    def layout_at(size: int) -> tuple[list[str], int, int, float]:
        font = load_font(size, weight, family)
        wrapped = _title_lines_for_font(
            text,
            font,
            usable_width,
            explicit_lines=manual_lines if manual_mode else None,
        )
        if not wrapped:
            return [], 0, 0, 0.0
        ratio = two_line_height_ratio if len(wrapped) == 2 else line_height_ratio
        line_height = max(size, round(size * ratio))
        block_height = (len(wrapped) - 1) * line_height + size
        widest = max(probe.textlength(line, font=font) for line in wrapped)
        return wrapped, line_height, block_height, widest

    minimum_size = max(1, minimum)
    best_size = minimum_size
    best_lines, line_height, _, _ = layout_at(minimum_size)
    for size in range(max(minimum_size, start), minimum_size - 1, -1):
        wrapped, candidate_line_height, block_height, widest = layout_at(size)
        if wrapped and widest <= usable_width and block_height <= max_height:
            best_size = size
            best_lines = wrapped
            line_height = candidate_line_height
            break
    if not best_lines:
        return {
            "content": "", "lines": [], "fontSize": minimum,
            "lineHeight": 0, "lineSpacings": [], "lineAlignments": [],
        }
    measure_font = load_font(best_size, weight, family)
    line_spacings = []
    line_alignments = ["justify"] * len(best_lines)
    for line in best_lines:
        gaps = max(1, len(line) - 1)
        line_width = probe.textlength(line, font=measure_font)
        line_spacings.append(round(max(0.0, (frame_width - line_width) / gaps), 2))
    if manual_mode:
        line_spacings = [0.0] * len(best_lines)
        line_alignments = []
    elif len(best_lines) == 2 and len(compact) in {5, 7}:
        line_alignments[1] = "left"
        line_spacings[1] = 0.0
    return {
        "content": "\n".join(best_lines),
        "lines": best_lines,
        "fontSize": best_size,
        "lineHeight": line_height,
        "lineSpacings": line_spacings,
        "lineAlignments": line_alignments,
    }


def create_document(job_id: str, product_url: str, background_url: str,
                    product_size: tuple[int, int], mean_rgb: tuple[int, int, int],
                    copy: dict[str, Any], style: str = "editorial",
                    model: dict[str, Any] | None = None,
                    variant_index: int = 0, variant_count: int = 1) -> dict[str, Any]:
    """按风格的字段配置生成图层：字段、区域、字号、层级全部来自 style_specs。"""
    model = model or load_model_for(style)
    spec = get_style_spec(style, variant_index)
    layout = spec.get("layout") or {}
    style_flags = model.get("style", {})
    product_name = ""
    name_field = spec.get("productNameField")
    if name_field:
        product_name = str(copy.get(name_field) or "").strip()
    if not product_name:
        product_name = next(
            (str(value).strip() for value in copy.values()
             if isinstance(value, str) and str(value).strip()),
            "",
        )
    body_font_decision = choose_body_font(
        {"category": spec.get("label", ""), **style_flags},
        product_name,
    )
    body_font = str(body_font_decision["fontId"])
    palette = adaptive_palette(mean_rgb)
    if style == "retro":
        palette = retro_palette(mean_rgb)
    product_rect = _product_rect(
        model, product_size,
        float(layout.get("productMinLeft", 0.0)),
        float(layout.get("productScale", 1.0)),
        float(layout.get("productShrink", 1.0)),
        float(layout.get("productMinTop", 0.0)),
    )

    oversized = bool(style_flags.get("oversizedHeadline", True))
    elements: list[dict[str, Any]] = [
        {
            "id": "product", "type": "image", "role": "product", "src": product_url,
            "x": product_rect[0], "y": product_rect[1], "width": product_rect[2],
            "height": product_rect[3], "rotation": 0, "zIndex": 2,
        },
    ]
    reflection_region = layout.get("reflectionRegion")
    if style == "style2" and variant_index == 3 and reflection_region in model.get("regions", {}):
        reflection_rect = _contained_rect(_region(model, reflection_region), product_size)
        elements.append({
            "id": "product-reflection", "type": "image", "role": "product-reflection",
            "src": product_url, "x": reflection_rect[0], "y": reflection_rect[1],
            "width": reflection_rect[2], "height": reflection_rect[3],
            "rotation": 0, "zIndex": 1,
            "opacity": float(layout.get("reflectionOpacity", 0.18)),
            "blur": int(layout.get("reflectionBlur", 22)),
            "flipX": True, "flipY": True,
        })
    point_rects: dict[str, list[tuple[int, int, int, int]]] = {}

    if style == "retro" and "year" in model.get("regions", {}):
        year_rect = _region(model, "year")
        elements.append({
            "id": "year-panel", "type": "shape", "role": "panel", "shape": "rect",
            "fill": palette["dark"], "opacity": 1, "radius": year_rect[3] // 2,
            "x": year_rect[0], "y": year_rect[1], "width": year_rect[2], "height": year_rect[3],
            "rotation": 0, "zIndex": 3,
        })
        elements.append(_text_element(
            "year", "badge", "2026", year_rect,
            _single_line_font_size("2026", year_rect[2] - 20, 48, 28, 900),
            palette["paper"], z_index=4, weight=900, align="center", vertical_align="middle",
        ))

    for field in spec["fields"]:
        key = field["key"]
        raw = copy.get(key)
        if field.get("attachTo"):
            base_rects = point_rects.get(field["attachTo"], [])
            values = [str(item).strip() for item in (raw or []) if str(item).strip()]
            start = int(field.get("font", 30))
            minimum = int(field.get("minFont", 16))
            weight = int(field.get("weight", 400))
            for index, (rect, value) in enumerate(zip(base_rects, values)):
                font_size = _single_line_font_size(value, rect[2], start, minimum, weight)
                spread = int(field.get("spread", 0))
                en_rect = (
                    rect[0] - spread,
                    rect[1] + rect[3] + int(field.get("gap", 3)),
                    rect[2] + spread * 2,
                    round(font_size * 1.5),
                )
                elements.append(_text_element(
                    f"{field.get('id', key)}-{index + 1}",
                    field.get("role", key), value, en_rect, font_size,
                    _resolve_color(field.get("color", "dark"), palette),
                    z_index=int(field.get("zIndex", 4)),
                    weight=weight,
                    align=field.get("align", "center"),
                    vertical_align="top",
                ))
            continue
        if field["kind"] == "text":
            content = str(raw or "").strip() or spec["defaults"].get(key, "")
            max_chars = int(field.get("maxChars", 0))
            if max_chars:
                content = content[:max_chars]
            if not content:
                continue
            if not field.get("wrap") and not field.get("lines"):
                content = re.sub(r"\s+", " ", content)
            source_content = content
            rect = _apply_pad(_region(model, field["regions"][0]), field.get("pad"))
            expand = field.get("expand")
            if expand:
                rect = (
                    rect[0] - int(expand[0]), rect[1] - int(expand[1]),
                    rect[2] + int(expand[0]) + int(expand[2]),
                    rect[3] + int(expand[1]) + int(expand[3]),
                )
            offset = field.get("offset")
            if offset:
                rect = (
                    rect[0] + int(offset[0]), rect[1] + int(offset[1]),
                    rect[2], rect[3],
                )
            weight = int(field.get("weight", 700))
            family = field.get("fontFamily")
            font_spec = field["font"]
            extras: dict[str, Any] = {}
            if field.get("autoLines"):
                start, minimum = font_spec if isinstance(font_spec, (list, tuple)) else (font_spec, font_spec)
                content, font_size, line_height = _auto_fit_text(
                    content, rect, int(start), int(minimum), weight, family, int(field["autoLines"]),
                )
                extras["lineHeight"] = line_height
            elif field.get("lines"):
                fixed_layout: dict[str, Any] | None = None
                if field.get("fixedTitleLines"):
                    start, minimum = (
                        font_spec
                        if isinstance(font_spec, (list, tuple))
                        else (font_spec, font_spec)
                    )
                    fixed_layout = layout_fixed_title(
                        content,
                        frame_width=rect[2],
                        start=int(start),
                        minimum=int(minimum),
                        weight=weight,
                        family=family,
                        max_height=int(field.get("maxBlockHeight", rect[3])),
                        line_height_ratio=float(field.get("lineHeightRatio", 1.08)),
                        two_line_height_ratio=float(field.get("twoLineHeightRatio", 1.18)),
                    )
                    content = fixed_layout["content"]
                    lines = fixed_layout["lines"]
                    font_size = int(fixed_layout["fontSize"])
                    extras["lineHeight"] = int(fixed_layout["lineHeight"])
                    extras["lineSpacings"] = fixed_layout["lineSpacings"]
                    extras["lineAlignments"] = fixed_layout["lineAlignments"]
                else:
                    lines = _split_title(content, int(field["lines"]))
                    content = "\n".join(lines)
                if fixed_layout is None and field.get("fillBox"):
                    font_size, line_height, spacing = _fit_lines(lines, rect, weight, family)
                    font_scale = float(field.get("fontScale", 1.0))
                    if font_scale != 1.0:
                        font_size = max(12, round(font_size * font_scale))
                        line_height = round(line_height * font_scale)
                    extras["lineHeight"] = line_height
                    extras["letterSpacing"] = spacing
                elif fixed_layout is None and field.get("flowFit"):
                    start, minimum = (
                        font_spec
                        if isinstance(font_spec, (list, tuple))
                        else (font_spec, font_spec)
                    )
                    font_size, line_height = _fit_flow_lines(
                        lines, rect, int(start), int(minimum), weight, family,
                        int(field.get("maxBlockWidth", rect[2])),
                        int(field.get("maxBlockHeight", rect[3])),
                        float(field.get("lineHeightRatio", 1.08)),
                    )
                    extras["lineHeight"] = line_height
                elif fixed_layout is None:
                    longest = max(lines, key=len) if lines else content
                    start, minimum = font_spec if isinstance(font_spec, (list, tuple)) else (font_spec, font_spec)
                    font_size = _single_line_font_size(longest, rect[2], int(start), int(minimum), weight)
                if field.get("lineHeight"):
                    extras["lineHeight"] = max(font_size, int(field["lineHeight"]))
                if fixed_layout is None and field.get("justifyLines"):
                    measure_font = load_font(font_size, weight, family)
                    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
                    line_spacings = []
                    for line in lines:
                        gaps = max(1, len(line) - 1)
                        line_width = probe.textlength(line, font=measure_font)
                        line_spacings.append(
                            round(max(0.0, (rect[2] - line_width) / gaps), 2)
                        )
                    extras["lineSpacings"] = line_spacings
            elif isinstance(font_spec, (list, tuple)):
                start, minimum = font_spec
                if "compactFont" in field and not oversized:
                    start, minimum = field["compactFont"]
                if field.get("wrap"):
                    # 换行字段按设定字号折行，不能按整段文字宽度缩字号。
                    font_size = int(start)
                else:
                    font_size = _single_line_font_size(content, rect[2], int(start), int(minimum), weight)
            else:
                font_size = int(font_spec)
            if field.get("wrap"):
                wrap_font = load_font(font_size, weight, family)
                content = _wrap_pixels(content, wrap_font, rect[2], int(field.get("maxLines", 8)))
            if field.get("stripPunctuation"):
                content = re.sub(r"[，,、；;。.!！?？]", "", content).strip()
                source_content = re.sub(
                    r"[，,、；;。.!！?？]",
                    "",
                    source_content,
                ).strip()

            # 浮窗按实际文字块自适应，保证包住所有字。
            panel = field.get("panel")
            if panel:
                measure_font = load_font(font_size, weight, family)
                probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
                block_lines = content.splitlines() or [""]
                line_height = int(extras.get("lineHeight") or round(font_size * 1.18))
                block_width = max(
                    (probe.textlength(item, font=measure_font) for item in block_lines),
                    default=0,
                )
                block_height = line_height * len(block_lines)
                align_mode = field.get("align", "left")
                vertical_mode = field.get("verticalAlign", "top")
                text_x = rect[0]
                if align_mode == "center":
                    text_x = rect[0] + max(0, (rect[2] - block_width) / 2)
                elif align_mode == "right":
                    text_x = rect[0] + max(0, rect[2] - block_width)
                text_y = rect[1]
                if vertical_mode == "middle":
                    text_y = rect[1] + max(0, (rect[3] - block_height) / 2)
                elif vertical_mode == "bottom":
                    text_y = rect[1] + max(0, rect[3] - block_height)
                panel_pad = list(panel.get("pad") or [0, 0, 0, 0])
                if panel.get("icon"):
                    # 左侧留出图标位，避免角标压住文字。
                    panel_pad[0] += 38
                panel_x = round(text_x) - int(panel_pad[0])
                panel_y = round(text_y) - int(panel_pad[1])
                panel_z = int(field.get("zIndex", 3)) - 1
                elements.append({
                    "id": f"{field.get('id', key)}-panel",
                    "type": "shape", "role": "panel", "shape": "rect",
                    "fill": _resolve_color(panel.get("fill", "#ffffff"), palette),
                    "opacity": float(panel.get("opacity", 0.55)),
                    "radius": int(panel.get("radius", 16)),
                    "x": panel_x,
                    "y": panel_y,
                    "width": round(block_width) + int(panel_pad[0]) + int(panel_pad[2]),
                    "height": round(block_height) + int(panel_pad[1]) + int(panel_pad[3]),
                    "rotation": 0, "zIndex": panel_z,
                })
                if panel.get("icon"):
                    elements.append({
                        "id": f"{field.get('id', key)}-icon",
                        "type": "shape", "role": "icon", "shape": "tech-corner",
                        "fill": palette["accent"], "opacity": 0.95,
                        "x": panel_x + 12, "y": panel_y + 12,
                        "width": 26, "height": 26,
                        "rotation": 0, "zIndex": panel_z,
                    })
            element = _text_element(
                field.get("id", key), field.get("role", key), content, rect, font_size,
                _resolve_color(field.get("color", "dark"), palette),
                z_index=int(field.get("zIndex", 3)), weight=weight,
                align=field.get("align", "left"),
                vertical_align=field.get("verticalAlign", "top"),
            )
            if family:
                element["fontFamily"] = family
            element.update(extras)
            element["sourceContent"] = source_content
            element["autoReflow"] = True
            element["preferredFontSize"] = int(font_size)
            element["preferredLineHeight"] = int(
                extras.get("lineHeight") or round(font_size * 1.18)
            )
            element["preferredLetterSpacing"] = float(
                extras.get("letterSpacing", 0.0)
            )
            if field.get("lines") and not field.get("fillBox"):
                # Text elements should report their real visual block instead of
                # the full template region, so overlap checks and editor bounds
                # reflect what readers actually see.
                line_height = int(extras.get("lineHeight") or round(font_size * 1.18))
                element["height"] = min(
                    rect[3], (len(lines) - 1) * line_height + font_size,
                )
            emboss = field.get("emboss")
            if emboss:
                offset = int(emboss.get("offset", 6))
                shadow = {**element}
                shadow["id"] = f"{element['id']}-emboss"
                shadow["role"] = f"{element.get('role', key)}-emboss"
                shadow["x"] = element["x"] + offset
                shadow["y"] = element["y"] + offset
                shadow["color"] = _desaturate(element["color"], float(emboss.get("gray", 0.55)))
                shadow["opacity"] = float(emboss.get("opacity", 0.45))
                shadow["zIndex"] = max(0, int(element["zIndex"]) - 1)
                elements.append(shadow)
            elements.append(element)
            continue

        max_chars = int(field.get("maxChars", 0))
        points = [
            str(item).strip()[:max_chars] if max_chars else str(item).strip()
            for item in (raw or []) if str(item).strip()
        ]
        points = points[: int(field.get("maxItems", 3))]
        layouts = field["layouts"].get(len(points), [])
        rects = [_region(model, layout[0]) for layout in layouts]
        if field.get("symmetric"):
            rects = _symmetric_rects(rects)
        point_rects[key] = rects
        for index, (layout, rect) in enumerate(zip(layouts, rects)):
            _, font_size, wrap_chars, max_lines = layout
            glow = field.get("glow")
            if glow:
                glow_pad = int(glow.get("pad", 10))
                glow_base = _resolve_color(field.get("color", "dark"), palette)
                if glow.get("lighten") is not None:
                    glow_color = _blend(glow_base, (255, 255, 255), float(glow["lighten"]))
                else:
                    glow_color = _darken(glow_base, float(glow.get("darken", 0.15)))
                elements.append({
                    "id": f"{key}-{index + 1}-glow",
                    "type": "shape", "role": "glow", "shape": "soft-shadow",
                    "fill": glow_color,
                    "opacity": float(glow.get("opacity", 0.18)),
                    "blur": int(glow.get("blur", 20)),
                    "x": rect[0] - glow_pad, "y": rect[1] - glow_pad,
                    "width": rect[2] + glow_pad * 2, "height": rect[3] + glow_pad * 2,
                    "rotation": 0, "zIndex": max(0, int(field.get("zIndex", 4)) - 1),
                })
            point_text = _wrap_copy(points[index], int(wrap_chars), int(max_lines))
            actual_font_size = int(font_size)
            if field.get("singleLine"):
                point_text = re.sub(r"\s+", " ", points[index]).strip()
                actual_font_size = _single_line_font_size(
                    point_text, rect[2], int(font_size), int(field.get("minFont", 18)),
                    int(field.get("weight", 700)),
                )
            point_element = _text_element(
                f"{key}-{index + 1}", field.get("role", key), point_text,
                rect, actual_font_size,
                _resolve_color(field.get("color", "dark"), palette),
                z_index=int(field.get("zIndex", 4)),
                weight=int(field.get("weight", 700)),
                align=field.get("align", "left"),
                vertical_align=field.get("verticalAlign", "top"),
            )
            point_shadow = field.get("shadow")
            if point_shadow:
                offset = int(point_shadow.get("offset", 3))
                tinted = {**point_element}
                tinted["id"] = f"{point_element['id']}-shadow"
                tinted["role"] = f"{point_element.get('role', key)}-shadow"
                tinted["x"] = point_element["x"] + offset
                tinted["y"] = point_element["y"] + offset
                tinted["color"] = _darken(point_element["color"], float(point_shadow.get("darken", 0.22)))
                tinted["opacity"] = float(point_shadow.get("opacity", 0.3))
                tinted["zIndex"] = max(0, int(point_element["zIndex"]) - 1)
                elements.append(tinted)
            elements.append(point_element)

    for element in elements:
        role = str(element.get("role", ""))
        base_role = re.sub(r"-(?:shadow|emboss)$", "", role)
        if element.get("type") == "text" and base_role not in TITLE_ROLES:
            element["fontFamily"] = body_font
            element["fontScope"] = "body"
        if element.get("type") == "text":
            fit_text_to_box(element)

    return {
        "id": f"{job_id}_learned_{variant_index}",
        "name": (
            f"{spec['label']} · 版式 {variant_index + 1}"
            if variant_count > 1 else spec["label"]
        ),
        "productName": product_name,
        "templateId": spec.get("templateId", f"learned-{style}-v1"),
        "backgroundProvider": "learned-style-renderer",
        "layoutModel": {"type": model["modelType"], "version": model["modelVersion"], "trainedSamples": model["trainedSamples"]},
        "palette": palette,
        "typography": {
            "bodyFont": body_font_decision,
            "rule": "除标题外所有文字使用同一正文字体",
        },
        "canvas": {"width": CANVAS[0], "height": CANVAS[1], "backgroundImage": background_url},
        "elements": elements,
    }
