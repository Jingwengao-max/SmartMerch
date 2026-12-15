"""Editable local imperfect-print collage route for SmartMerch."""

from __future__ import annotations

import colorsys
import hashlib
import random
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter


CANVAS = (1080, 1440)
GROUND = "#F4F0E6"
BLACK = "#171717"
JUMP = "#F2B51D"
PALE = "#FBF8F0"
INKS = (
    (0.00, "signal red", "#D94A38"),
    (0.08, "warm orange", "#E2672F"),
    (0.55, "spot blue", "#2574D8"),
    (0.72, "violet", "#6A4BC3"),
    (0.91, "magenta", "#C43F78"),
)


def _primary_ink(mean_rgb: tuple[int, int, int]) -> tuple[str, str]:
    red, green, blue = (value / 255 for value in mean_rgb)
    hue, _, saturation = colorsys.rgb_to_hls(red, green, blue)
    if saturation < 0.12:
        return "spot blue", "#2574D8"
    _, name, value = min(INKS, key=lambda item: min(abs(hue - item[0]), 1 - abs(hue - item[0])))
    return name, value


def compile_recipe(copy: dict[str, Any], mean_rgb: tuple[int, int, int]) -> dict[str, Any]:
    title = str(copy.get("title") or copy.get("theme") or "今日上新").strip()[:6]
    subtitle = str(copy.get("subtitle") or copy.get("phrase") or "A SMALL DAILY OBJECT").strip()[:28]
    description = str(copy.get("description") or copy.get("note") or "一件熟悉的商品，被重新放进纸张、油墨与日常目光之间。").strip()[:64]
    raw_facts = copy.get("facts") or copy.get("sellingPoints") or []
    if isinstance(raw_facts, str):
        raw_facts = [part.strip() for part in raw_facts.replace("，", ",").split(",") if part.strip()]
    facts = [str(value).strip()[:16] for value in raw_facts if str(value).strip()][:3]
    while len(facts) < 3:
        facts.append(("真实商品", "限墨印刷", "日常使用")[len(facts)])
    digest = hashlib.sha256(f"{title}|{subtitle}|{description}|{'|'.join(facts)}".encode("utf-8")).digest()
    ink_name, ink_hex = _primary_ink(mean_rgb)
    return {
        "title": title,
        "subtitle": subtitle.upper(),
        "description": description,
        "facts": facts,
        "edition": f"SM / {digest[0]:02d}{digest[1]:02d} / ED.{digest[2] % 9 + 1}",
        "primaryInkName": ink_name,
        "primaryInk": ink_hex,
        "blackInk": BLACK,
        "jumpInk": JUMP,
        "ground": GROUND,
        "imageSide": "right" if digest[3] % 2 == 0 else "left",
        "tilt": (-1.5, -0.8, 0.7, 1.3)[digest[4] % 4],
        "groundRatio": 0.38,
        "primaryInkDuty": "large spot-color image field",
        "blackInkDuty": "typography and rules",
        "jumpInkDuty": "one tape-like reveal under five percent",
        "printBoolean": "overprint",
        "mechanism": "torn-paper collage around an untouched product cutout",
        "behavior": "still",
        "volume": "balanced",
    }


def _paper(recipe: dict[str, Any]) -> Image.Image:
    image = Image.new("RGB", CANVAS, (244, 240, 230))
    seed = int.from_bytes(hashlib.sha256(recipe["edition"].encode()).digest()[:8], "big")
    rng = random.Random(seed)
    noise = Image.new("L", (135, 180))
    noise.putdata([max(0, min(255, round(rng.gauss(128, 10)))) for _ in range(135 * 180)])
    noise = noise.resize(CANVAS, Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(6))
    dark = Image.new("RGB", CANVAS, (233, 228, 216))
    light = Image.new("RGB", CANVAS, (250, 247, 239))
    image = Image.blend(image, Image.composite(light, dark, noise), 0.16)
    draw = ImageDraw.Draw(image, "RGBA")
    for _ in range(360):
        x, y = rng.randrange(CANVAS[0]), rng.randrange(CANVAS[1])
        draw.line((x, y, min(1079, x + rng.randrange(3, 22)), y), fill=(55, 48, 38, rng.randrange(4, 12)))
    return image


def _ragged_edge(start: int, end: int, fixed: int, horizontal: bool, rng: random.Random, step: int = 24) -> list[tuple[int, int]]:
    points = []
    for value in range(start, end + 1, step):
        offset = rng.randint(-10, 10)
        points.append((value, fixed + offset) if horizontal else (fixed + offset, value))
    if points[-1][0 if horizontal else 1] != end:
        points.append((end, fixed + rng.randint(-10, 10)) if horizontal else (fixed + rng.randint(-10, 10), end))
    return points


def _torn_sheet(recipe: dict[str, Any], size: tuple[int, int] = (790, 760)) -> Image.Image:
    width, height = size
    seed = int.from_bytes(hashlib.sha256((recipe["edition"] + "torn").encode()).digest()[:8], "big")
    rng = random.Random(seed)
    polygon = (
        _ragged_edge(14, width - 14, 15, True, rng)
        + _ragged_edge(15, height - 15, width - 15, False, rng)
        + list(reversed(_ragged_edge(14, width - 14, height - 15, True, rng)))
        + list(reversed(_ragged_edge(15, height - 15, 15, False, rng)))
    )
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image, "RGBA")
    draw.polygon(polygon, fill=(251, 248, 240, 255))
    for _ in range(260):
        x, y = rng.randrange(width), rng.randrange(height)
        if image.getpixel((x, y))[3]:
            draw.line((x, y, min(width - 1, x + rng.randrange(2, 18)), y), fill=(80, 70, 55, rng.randrange(4, 12)))
    return image


def generate_assets(directory: Path, product: Image.Image, copy: dict[str, Any], mean_rgb: tuple[int, int, int]) -> dict[str, Any]:
    recipe = compile_recipe(copy, mean_rgb)
    directory.mkdir(parents=True, exist_ok=True)
    paper_path = directory / "collage_paper.jpg"
    torn_path = directory / "collage_torn_sheet.png"
    _paper(recipe).save(paper_path, quality=94)
    _torn_sheet(recipe).save(torn_path)
    return {
        "recipe": recipe, "paperPath": paper_path, "tornPath": torn_path,
        "productSize": product.size,
    }


def _wrap(value: str, limit: int) -> str:
    lines: list[str] = []
    for paragraph in value.splitlines() or [""]:
        if not paragraph:
            lines.append("")
            continue
        lines.extend(
            paragraph[index:index + limit]
            for index in range(0, len(paragraph), limit)
        )
    return "\n".join(lines)


def layered_elements(paper_url: str, torn_url: str, product_url: str, product_size: tuple[int, int], recipe: dict[str, Any]) -> list[dict[str, Any]]:
    right = recipe["imageSide"] == "right"
    field_x = 310 if right else 70
    torn_x = field_x + 30
    source_w, source_h = product_size
    scale = min(590 / max(1, source_w), 620 / max(1, source_h))
    product_w, product_h = round(source_w * scale), round(source_h * scale)
    product_x = torn_x + (790 - product_w) // 2
    product_y = 115 + (700 - product_h) // 2
    text_x = 70 if right else 750
    facts = recipe["facts"]
    return [
        {"id": "collage-paper", "type": "image", "role": "background", "src": paper_url, "x": 0, "y": 0, "width": 1080, "height": 1440, "rotation": 0, "zIndex": 0},
        {"id": "collage-spot-field", "type": "shape", "role": "main-ink", "shape": "rect", "fill": recipe["primaryInk"], "opacity": 1, "radius": 0, "x": field_x, "y": 70, "width": 820, "height": 820, "rotation": recipe["tilt"], "zIndex": 1},
        {"id": "collage-torn-sheet", "type": "image", "role": "torn-paper", "src": torn_url, "x": torn_x, "y": 95, "width": 790, "height": 760, "rotation": -recipe["tilt"] * 0.45, "zIndex": 2},
        {"id": "collage-product", "type": "image", "role": "product", "src": product_url, "x": product_x, "y": product_y, "width": product_w, "height": product_h, "rotation": 0, "zIndex": 3},
        {"id": "collage-tape", "type": "shape", "role": "jump-ink", "shape": "rect", "fill": recipe["jumpInk"], "opacity": 0.96, "radius": 0, "x": field_x + 40, "y": 790, "width": 220, "height": 42, "rotation": -5, "zIndex": 4},
        {"id": "collage-title", "type": "text", "role": "title", "content": recipe["title"], "sourceContent": recipe["title"], "autoReflow": True, "preferredFontSize": 80, "preferredLineHeight": 92, "preferredLetterSpacing": 1.0, "x": 78, "y": 940, "width": 900, "height": 105, "rotation": 0, "zIndex": 5, "fontSize": 80, "fontWeight": 900, "fontFamily": "sans", "letterSpacing": 1.0, "lineHeight": 92, "color": recipe["blackInk"], "textAlign": "left", "verticalAlign": "top"},
        {"id": "collage-subtitle", "type": "text", "role": "subtitle", "content": recipe["subtitle"], "sourceContent": recipe["subtitle"], "autoReflow": True, "preferredFontSize": 20, "preferredLineHeight": 28, "preferredLetterSpacing": 2.4, "x": 80, "y": 1055, "width": 910, "height": 42, "rotation": 0, "zIndex": 5, "fontSize": 20, "fontWeight": 700, "fontFamily": "sans", "letterSpacing": 2.4, "lineHeight": 28, "color": recipe["primaryInk"], "textAlign": "left", "verticalAlign": "top"},
        {"id": "collage-description", "type": "text", "role": "intro", "content": _wrap(recipe["description"], 18), "sourceContent": recipe["description"], "autoReflow": True, "preferredFontSize": 25, "preferredLineHeight": 38, "preferredLetterSpacing": 0.2, "x": 80, "y": 1135, "width": 570, "height": 150, "rotation": 0, "zIndex": 5, "fontSize": 25, "fontWeight": 400, "fontFamily": "serif", "letterSpacing": 0.2, "lineHeight": 38, "color": recipe["blackInk"], "textAlign": "left", "verticalAlign": "top"},
        {"id": "collage-facts", "type": "text", "role": "sellingPoint", "content": f"01  {facts[0]}\n02  {facts[1]}\n03  {facts[2]}", "sourceContent": f"01  {facts[0]}\n02  {facts[1]}\n03  {facts[2]}", "autoReflow": False, "preferredFontSize": 18, "preferredLineHeight": 39, "preferredLetterSpacing": 0.7, "x": 710, "y": 1135, "width": 300, "height": 145, "rotation": 0, "zIndex": 5, "fontSize": 18, "fontWeight": 700, "fontFamily": "sans", "letterSpacing": 0.7, "lineHeight": 39, "color": recipe["blackInk"], "textAlign": "left", "verticalAlign": "top"},
        {"id": "collage-rule", "type": "shape", "role": "rule", "shape": "rect", "fill": recipe["blackInk"], "opacity": 1, "radius": 0, "x": 80, "y": 1325, "width": 930, "height": 2, "rotation": 0, "zIndex": 5},
        {"id": "collage-edition", "type": "text", "role": "footer", "content": f"IMPERFECT PRINT / {recipe['edition']} / {recipe['primaryInkName'].upper()}", "x": 80, "y": 1350, "width": 930, "height": 32, "rotation": 0, "zIndex": 5, "fontSize": 14, "fontWeight": 600, "fontFamily": "sans", "letterSpacing": 1.7, "lineHeight": 20, "color": recipe["blackInk"], "textAlign": "left", "verticalAlign": "top"},
    ]


def evaluate(recipe: dict[str, Any], elements: list[dict[str, Any]]) -> dict[str, Any]:
    roles = {element.get("role") for element in elements}
    checks = {
        "warmPaperGround": recipe.get("ground") == GROUND,
        "limitedInkRoles": all(recipe.get(key) for key in ("primaryInk", "blackInk", "jumpInk")),
        "singleTornReveal": sum(1 for element in elements if element.get("role") == "torn-paper") == 1,
        "recognizableSubject": "product" in roles,
        "topImageBottomCard": any(element.get("id") == "collage-title" and element.get("y", 0) > 900 for element in elements),
        "editableLayers": len(elements) == 11,
    }
    return {"passed": all(checks.values()), "checks": checks, "layerCount": len(elements)}
