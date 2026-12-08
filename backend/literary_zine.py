"""Layered literary-zine route with a locally generated paper substrate."""

from __future__ import annotations

import colorsys
import hashlib
import random
import unicodedata
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter


CANVAS = (1080, 1800)  # faithful 3:5 default
POSITIONS = ("center-high", "center-low", "left-middle", "right-middle", "lower-left third", "upper-right third")
LAYOUTS = ("center-fragment", "lower-left-float", "upper-right-block", "dual-panel", "irregular-cutout", "type-led", "dot-orbit", "single-specimen", "diagonal-notes", "edge-counterweight")
TEXTURES = ("xerox softness", "risograph grain", "letterpress ink bleed", "halftone degradation", "scan noise and paper fibers", "slight misregistration")
TYPE_MODES = ("short phrase pressed against the image edge", "archive microtext", "low-contrast gray ghost text", "almost textless with one tiny caption")


def _pick(items: tuple[str, ...], seed: bytes, offset: int) -> str:
    return items[seed[offset] % len(items)]


def _accent(mean_rgb: tuple[int, int, int]) -> tuple[str, str]:
    red, green, blue = (value / 255 for value in mean_rgb)
    hue, _, _ = colorsys.rgb_to_hls(red, green, blue)
    choices = (
        (0.03, "tomato red", "#E23D28"),
        (0.10, "orange", "#F06424"),
        (0.17, "lemon yellow", "#F2D322"),
        (0.30, "pear green", "#75B843"),
        (0.52, "cyan", "#00A7C4"),
        (0.64, "cobalt blue", "#2452C6"),
        (0.76, "violet", "#7446B8"),
        (0.92, "magenta pink", "#D93882"),
    )
    _, name, value = min(choices, key=lambda item: abs(hue - item[0]))
    return name, value


def compile_recipe(copy: dict[str, Any], mean_rgb: tuple[int, int, int]) -> dict[str, Any]:
    theme = str(copy.get("theme") or copy.get("name") or "daily object").strip()[:40]
    phrase = str(copy.get("phrase") or theme).strip()[:24]
    note = str(copy.get("note") or "").strip()[:70]
    digest = hashlib.sha256(f"{theme}|{phrase}|{note}".encode("utf-8")).digest()
    hue_name, hue_hex = _accent(mean_rgb)
    return {
        "theme": theme,
        "shortText": phrase,
        "note": note,
        "layout": _pick(LAYOUTS, digest, 0),
        "position": _pick(POSITIONS, digest, 1),
        "negativeSpace": 70 + digest[2] % 21,
        "clusterScale": 8 + digest[3] % 18,
        "focalForm": "small high-preservation product photo clipping",
        "texture": _pick(TEXTURES, digest, 4),
        "typography": _pick(TYPE_MODES, digest, 5),
        "mainHue": hue_name,
        "mainHueHex": hue_hex,
        "mood": str(copy.get("mood") or "quiet, poetic, archival and diary-like")[:60],
        "decorativeSystem": "one fine annotation line or no decorative marks",
        "preservation": "high",
    }


def typography_elements(recipe: dict[str, Any]) -> list[dict[str, Any]]:
    """Add exact, editable local type without turning the result into an ad."""
    position = recipe["position"]
    if position in {"center-high", "upper-right third", "right-middle"}:
        phrase_rect = (78, 1240, 650, 230)
        note_rect = (78, 1510, 470, 150)
        align = "left"
    else:
        phrase_rect = (350, 105, 650, 230)
        note_rect = (620, 365, 360, 160)
        align = "right"
    def wrap_chars(value: str, limit: float) -> str:
        value = value.strip()
        lines: list[str] = []
        current = ""
        current_units = 0.0
        for character in value:
            if character.isspace():
                units = 0.35
            elif unicodedata.east_asian_width(character) in {"W", "F"}:
                units = 1.0
            else:
                units = 0.55
            if current and current_units + units > limit:
                lines.append(current.rstrip())
                current = character.lstrip()
                current_units = 0.0 if not current else units
            else:
                current += character
                current_units += units
        if current:
            lines.append(current.rstrip())
        return "\n".join(lines)

    phrase = recipe["shortText"] or recipe["theme"]
    note = recipe.get("note") or f"A quiet object note about {recipe['theme']}."
    return [
        {
            "id": "literary-phrase", "type": "text", "role": "title",
            # 62px CJK serif glyphs plus tracking need roughly 64px each.
            # Nine characters stay safely inside a 650px editor/export box.
            "content": wrap_chars(phrase, 9), "x": phrase_rect[0], "y": phrase_rect[1],
            "width": phrase_rect[2], "height": phrase_rect[3],
            "rotation": 0, "zIndex": 4, "fontSize": 62, "fontWeight": 500,
            "fontFamily": "serif", "letterSpacing": 1.2, "lineHeight": 72,
            "color": "#292826", "textAlign": align, "verticalAlign": "top",
        },
        {
            "id": "literary-theme", "type": "text", "role": "label",
            "content": recipe["theme"].upper()[:28], "x": 72, "y": 76,
            "width": 560, "height": 46, "rotation": 0, "zIndex": 4,
            "fontSize": 20, "fontWeight": 700, "fontFamily": "sans",
            "letterSpacing": 2.4, "lineHeight": 26, "color": recipe["mainHueHex"],
            "textAlign": "left", "verticalAlign": "top",
        },
        {
            "id": "literary-note", "type": "text", "role": "intro",
            "content": wrap_chars(note, 16), "x": note_rect[0], "y": note_rect[1],
            "width": note_rect[2], "height": note_rect[3],
            "rotation": 0, "zIndex": 4, "fontSize": 25, "fontWeight": 400,
            "fontFamily": "serif", "letterSpacing": 0.3, "lineHeight": 36,
            "color": "#5a5752", "textAlign": align, "verticalAlign": "top",
        },
        {
            "id": "literary-index", "type": "text", "role": "footer",
            "content": "OBJECT NOTE / PRIVATE EDITION / SMARTMERCH",
            "x": 72, "y": 1718, "width": 936, "height": 34,
            "rotation": 0, "zIndex": 4, "fontSize": 16, "fontWeight": 500,
            "fontFamily": "sans", "letterSpacing": 2.0, "lineHeight": 22,
            "color": "#77736d", "textAlign": "left", "verticalAlign": "top",
        },
    ]


def layered_elements(
    background_url: str,
    product_url: str,
    product_size: tuple[int, int],
    recipe: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build a fully editable background, product, decoration and type stack."""
    centers = {
        "center-high": (0.50, 0.36), "center-low": (0.50, 0.64),
        "left-middle": (0.28, 0.50), "right-middle": (0.72, 0.50),
        "lower-left third": (0.30, 0.68), "upper-right third": (0.70, 0.32),
    }
    center_x, center_y = centers.get(recipe["position"], (0.5, 0.5))
    source_w, source_h = product_size
    aspect = source_w / max(1, source_h)
    target_area = CANVAS[0] * CANVAS[1] * recipe["clusterScale"] / 100
    height = min(680, max(260, round((target_area / max(0.1, aspect)) ** 0.5)))
    width = min(520, max(180, round(height * aspect)))
    if width == 520:
        height = round(width / max(0.1, aspect))
    x = round(CANVAS[0] * center_x - width / 2)
    y = round(CANVAS[1] * center_y - height / 2)
    x = max(50, min(CANVAS[0] - width - 50, x))
    y = max(150, min(CANVAS[1] - height - 170, y))
    accent = recipe["mainHueHex"]
    elements = [
        {
            "id": "literary-paper", "type": "image", "role": "background",
            "src": background_url, "x": 0, "y": 0, "width": CANVAS[0],
            "height": CANVAS[1], "rotation": 0, "zIndex": 0,
        },
        {
            "id": "literary-accent-block", "type": "shape", "role": "accent",
            "shape": "rect", "fill": accent, "opacity": 0.92, "radius": 0,
            "x": max(40, x - 34), "y": y + round(height * 0.64),
            "width": max(90, round(width * 0.38)), "height": max(30, round(height * 0.12)),
            "rotation": -3, "zIndex": 1,
        },
        {
            "id": "literary-product", "type": "image", "role": "product",
            "src": product_url, "x": x, "y": y, "width": width, "height": height,
            "rotation": 0, "zIndex": 2,
        },
        {
            "id": "literary-rule", "type": "shape", "role": "annotation",
            "shape": "rect", "fill": "#5e5a55", "opacity": 0.82, "radius": 0,
            "x": min(CANVAS[0] - 250, x + width + 24), "y": y + round(height * 0.42),
            "width": 210, "height": 2, "rotation": 0, "zIndex": 3,
        },
        {
            "id": "literary-dot", "type": "shape", "role": "registration-mark",
            "shape": "rect", "fill": accent, "opacity": 1, "radius": 9,
            "x": min(CANVAS[0] - 30, x + width + 18), "y": y + round(height * 0.42) - 8,
            "width": 18, "height": 18, "rotation": 0, "zIndex": 3,
        },
    ]
    elements.extend(typography_elements(recipe))
    return elements


def _local_paper(recipe: dict[str, Any]) -> Image.Image:
    """Create restrained scanned paper without an external image model."""
    seed_text = f"{recipe['theme']}|{recipe['shortText']}|{recipe['texture']}"
    seed = int.from_bytes(hashlib.sha256(seed_text.encode("utf-8")).digest()[:8], "big")
    rng = random.Random(seed)
    base_choices = ((242, 237, 225), (239, 233, 219), (244, 240, 231), (235, 230, 217))
    base = base_choices[seed % len(base_choices)]
    paper = Image.new("RGB", CANVAS, base)

    # Low-frequency uneven scanner density.
    noise_size = (135, 225)
    values = [max(0, min(255, 128 + round(rng.gauss(0, 13)))) for _ in range(noise_size[0] * noise_size[1])]
    cloud = Image.new("L", noise_size)
    cloud.putdata(values)
    cloud = cloud.resize(CANVAS, Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(7))
    cool = Image.new("RGB", CANVAS, tuple(max(0, value - 10) for value in base))
    warm = Image.new("RGB", CANVAS, tuple(min(255, value + 8) for value in base))
    tonal = Image.composite(warm, cool, cloud)
    paper = Image.blend(paper, tonal, 0.24)

    draw = ImageDraw.Draw(paper, "RGBA")
    # Fine fibers, short enough to read as paper rather than illustration.
    for _ in range(720):
        x = rng.randrange(CANVAS[0])
        y = rng.randrange(CANVAS[1])
        length = rng.randrange(4, 34)
        shade = rng.choice(((88, 78, 62, 13), (255, 255, 250, 19), (132, 112, 82, 10)))
        draw.line((x, y, min(CANVAS[0] - 1, x + length), y + rng.choice((-1, 0, 1))), fill=shade, width=1)
    for _ in range(420):
        x = rng.randrange(CANVAS[0])
        y = rng.randrange(CANVAS[1])
        radius = rng.choice((1, 1, 1, 2))
        draw.ellipse((x, y, x + radius, y + radius), fill=(65, 58, 48, rng.randrange(7, 19)))
    return paper.filter(ImageFilter.GaussianBlur(0.18))


def evaluate(image: Image.Image, *, require_accent: bool = True) -> dict[str, Any]:
    probe = image.resize((180, 300), Image.Resampling.BILINEAR).convert("RGB")
    corners = [probe.getpixel((2, 2)), probe.getpixel((177, 2)), probe.getpixel((2, 297)), probe.getpixel((177, 297))]
    paper = tuple(round(sum(pixel[i] for pixel in corners) / 4) for i in range(3))
    total = probe.width * probe.height
    open_pixels = 0
    chromatic = 0
    pixels = probe.load()
    for y in range(probe.height):
        for x in range(probe.width):
            red, green, blue = pixels[x, y]
            if sum(abs(value - paper[i]) for i, value in enumerate((red, green, blue))) < 72:
                open_pixels += 1
            _, lightness, saturation = colorsys.rgb_to_hls(red / 255, green / 255, blue / 255)
            if saturation > 0.48 and 0.18 < lightness < 0.86:
                chromatic += 1
    open_ratio = open_pixels / total
    color_ratio = chromatic / total
    checks = {
        "ratio3x5": image.width * 5 == image.height * 3,
        "openPaper": 0.66 <= open_ratio <= (0.995 if require_accent else 1.0),
        "visibleAccent": (0.004 <= color_ratio <= 0.08) if require_accent else True,
    }
    return {"passed": all(checks.values()), "checks": checks, "openPaperRatio": round(open_ratio, 3), "accentRatio": round(color_ratio, 3)}


def generate(target: Path, copy: dict[str, Any], mean_rgb: tuple[int, int, int]) -> dict[str, Any]:
    recipe = compile_recipe(copy, mean_rgb)
    final_image = _local_paper(recipe)
    quality = evaluate(final_image, require_accent=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    final_image.save(target, quality=95)
    return {"recipe": recipe, "prompt": "local procedural paper texture", "quality": quality}
