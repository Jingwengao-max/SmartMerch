"""Helpers for transparent decoration assets and aspect-safe placement."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image


LIBRARY_DIR = Path(__file__).resolve().parent / "decorations"
REAL_LIBRARY_DIR = LIBRARY_DIR / "real"
SEMANTIC_TAG_BOOSTS = {
    "相机": ("摄像", "镜头", "视觉设备"),
    "咖啡杯": ("随行杯", "水杯", "杯子"),
    "茶杯": ("随行杯", "水杯", "杯子"),
    "马克杯": ("随行杯", "水杯", "杯子"),
    "手机": ("智能设备", "移动设备"),
    "台灯": ("灯具", "照明"),
}


def imported_decorations() -> list[dict[str, Any]]:
    """Return validated metadata for optional manual asset browsing."""
    catalog_path = REAL_LIBRARY_DIR / "catalog.json"
    if not catalog_path.is_file():
        return []
    try:
        items = json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            continue
        target = REAL_LIBRARY_DIR / Path(str(item.get("src", ""))).name
        if not target.is_file():
            continue
        try:
            with Image.open(target) as image:
                asset_width, asset_height = image.size
        except (OSError, ValueError):
            continue
        category = str(item.get("category", "其他"))
        name = str(item.get("name", ""))
        normalized.append({
            **item,
            "category": category,
            "kind": str(item.get("kind") or (
                "decoration" if category in {"节庆", "自然", "艺术"} else "item"
            )),
            "tags": list(dict.fromkeys([
                *[
                    str(tag)
                    for tag in item.get("tags", [])
                    if str(tag).strip()
                ],
                *SEMANTIC_TAG_BOOSTS.get(name, ()),
            ])),
            "src": f"/decorations/real/{target.name}",
            "width": asset_width,
            "height": asset_height,
            "aspectRatio": round(asset_width / max(1, asset_height), 6),
        })
    return normalized


def fit_rect_in_slot(slot: dict[str, Any],
                     asset_size: tuple[int, int] | None) -> tuple[int, int, int, int]:
    """Contain an asset in a decoration slot without changing its aspect ratio."""
    x = round(float(slot.get("x", 0)))
    y = round(float(slot.get("y", 0)))
    width = max(1, round(float(slot.get("width", 1))))
    height = max(1, round(float(slot.get("height", 1))))
    if not asset_size or asset_size[0] <= 0 or asset_size[1] <= 0:
        return x, y, width, height
    asset_ratio = asset_size[0] / asset_size[1]
    target_ratio = width / height
    if asset_ratio > target_ratio:
        fitted_width = width
        fitted_height = max(1, round(width / asset_ratio))
    else:
        fitted_height = height
        fitted_width = max(1, round(height * asset_ratio))
    return (
        x + (width - fitted_width) // 2,
        y + (height - fitted_height) // 2,
        fitted_width,
        fitted_height,
    )


def append_decoration(document: dict[str, Any], slot: dict[str, Any],
                      asset: dict[str, Any], element_id: str,
                      source_strategy: str) -> dict[str, Any]:
    """Append one mandatory decoration while keeping its original proportions."""
    x, y, width, height = fit_rect_in_slot(
        slot,
        (int(asset.get("width", 0)), int(asset.get("height", 0))),
    )
    element = {
        "id": element_id,
        "type": "image",
        "role": str(slot.get("role", "decoration")),
        "slotId": slot.get("slotId", element_id),
        "src": asset["src"],
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "rotation": float(slot.get("rotation", 0)),
        "zIndex": int(slot.get("zIndex", 2)),
        "opacity": max(0.0, min(1.0, float(slot.get("opacity", 0.9)))),
        "sourceStrategy": source_strategy,
    }
    document.setdefault("elements", []).append(element)
    return element
