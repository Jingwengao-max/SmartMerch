"""Faithful single-image route adapted from gc-minimal-zine-poster (MIT)."""

from __future__ import annotations

import base64
import colorsys
import hashlib
import io
import os
from pathlib import Path
from typing import Any

import requests
from PIL import Image


CANVAS = (1080, 1800)  # faithful 3:5 default
POSITIONS = ("center-high", "center-low", "left-middle", "right-middle", "lower-left third", "upper-right third")
LAYOUTS = ("center-fragment", "lower-left-float", "upper-right-block", "dual-panel", "irregular-cutout", "type-led", "dot-orbit", "single-specimen", "diagonal-notes", "edge-counterweight")
TEXTURES = ("xerox softness", "risograph grain", "letterpress ink bleed", "halftone degradation", "scan noise and paper fibers", "slight misregistration")
TYPE_MODES = ("short phrase pressed against the image edge", "archive microtext", "low-contrast gray ghost text", "almost textless with one tiny caption")


def configured() -> bool:
    return bool(os.getenv("IMAGE_API_URL", "").strip() and os.getenv("IMAGE_API_KEY", "").strip())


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


def compile_prompt(recipe: dict[str, Any], retry_note: str = "") -> str:
    prompt = (
        f"Tall vertical 3:5 empty paper field, full-frame warm ivory aged paper with visible fibers, fine grain, dust and scan noise, no border and no mockup. Keep the entire canvas calm and open, with gently uneven analog paper density.\n\n"
        f"Generate only a flat scanned paper substrate for a later layered editorial composition. Leave the {recipe['position']} area visually quiet for a separately composited product cluster. Render no product, object, photograph, illustration, silhouette, clipping or focal symbol.\n\n"
        f"Render no letters, words, logos, pseudo-text, typographic marks, color blocks, annotation lines or decorative graphics. Use only subtle {recipe['texture']} in neutral warm paper and restrained grayscale fibers.\n\n"
        f"Flat orthographic scanned-paper appearance, matte absorbent surface, diffuse light, low contrast, {recipe['mood']}. Avoid scenes, objects, commercial graphics, product ads, borders, mockups, hard shadows, depth of field, 3D, neon, collage, colored accents and clean digital white."
    )
    return prompt + (f"\n\nRevision requirement: {retry_note}" if retry_note else "")


def typography_elements(recipe: dict[str, Any]) -> list[dict[str, Any]]:
    """Add exact, editable local type without turning the result into an ad."""
    position = recipe["position"]
    if position in {"center-high", "upper-right third", "right-middle"}:
        phrase_rect = (78, 1260, 650, 170)
        note_rect = (78, 1450, 470, 150)
        align = "left"
    else:
        phrase_rect = (350, 105, 650, 170)
        note_rect = (620, 300, 360, 160)
        align = "right"
    def wrap_chars(value: str, limit: int) -> str:
        value = value.strip()
        return "\n".join(value[index:index + limit] for index in range(0, len(value), limit))

    phrase = recipe["shortText"] or recipe["theme"]
    note = recipe.get("note") or f"A quiet object note about {recipe['theme']}."
    return [
        {
            "id": "literary-phrase", "type": "text", "role": "title",
            "content": wrap_chars(phrase, 12), "x": phrase_rect[0], "y": phrase_rect[1],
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


def _endpoint() -> str:
    url = os.environ["IMAGE_API_URL"].strip().rstrip("/")
    if url.endswith("/images/generations"):
        return url
    return f"{url}/images/generations"


def _decode_image(response: requests.Response) -> Image.Image:
    if not response.ok:
        try:
            detail = response.json().get("error", {}).get("message")
        except Exception:
            detail = None
        raise RuntimeError(detail or f"图片生成接口返回 HTTP {response.status_code}")
    payload = response.json()
    item = (payload.get("data") or [{}])[0]
    if item.get("b64_json"):
        raw = base64.b64decode(item["b64_json"])
    elif item.get("url"):
        download = requests.get(item["url"], timeout=90)
        download.raise_for_status()
        raw = download.content
    else:
        raise RuntimeError("图片生成接口没有返回图像。")
    return Image.open(io.BytesIO(raw)).convert("RGB")


def _crop_3_5(image: Image.Image) -> Image.Image:
    target_ratio = 3 / 5
    ratio = image.width / image.height
    if ratio > target_ratio:
        width = round(image.height * target_ratio)
        left = (image.width - width) // 2
        image = image.crop((left, 0, left + width, image.height))
    elif ratio < target_ratio:
        height = round(image.width / target_ratio)
        top = (image.height - height) // 2
        image = image.crop((0, top, image.width, top + height))
    return image.resize(CANVAS, Image.Resampling.LANCZOS)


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
        "openPaper": 0.66 <= open_ratio <= 0.94,
        "visibleAccent": (0.004 <= color_ratio <= 0.08) if require_accent else True,
    }
    return {"passed": all(checks.values()), "checks": checks, "openPaperRatio": round(open_ratio, 3), "accentRatio": round(color_ratio, 3)}


def generate(target: Path, copy: dict[str, Any], mean_rgb: tuple[int, int, int]) -> dict[str, Any]:
    if not configured():
        raise RuntimeError("文艺风格需要配置 IMAGE_API_URL、IMAGE_API_KEY 和 IMAGE_MODEL。")
    recipe = compile_recipe(copy, mean_rgb)
    feedback = ""
    final_image = None
    quality = None
    final_prompt = ""
    for _ in range(2):
        final_prompt = compile_prompt(recipe, feedback)
        response = requests.post(
            _endpoint(),
            headers={
                "Authorization": f"Bearer {os.environ['IMAGE_API_KEY'].strip()}",
                "Content-Type": "application/json",
            },
            json={
                "model": os.getenv("IMAGE_MODEL", "gpt-image-1"),
                "prompt": final_prompt,
                "size": os.getenv("IMAGE_SIZE", "1024x1536"),
                "response_format": "b64_json",
            },
            timeout=240,
        )
        final_image = _crop_3_5(_decode_image(response))
        quality = evaluate(final_image, require_accent=False)
        if quality["passed"]:
            break
        feedback = "Remove every object, mark and colored element; return only an empty warm scanned-paper field."
    target.parent.mkdir(parents=True, exist_ok=True)
    final_image.save(target, quality=95)
    return {"recipe": recipe, "prompt": final_prompt, "quality": quality}
