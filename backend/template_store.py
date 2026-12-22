"""Persist compiled templates and list reusable template summaries."""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from background_texture import (
    normalize_intensity,
    normalize_scale,
    normalize_texture,
)
from template_compiler import normalize_template


def _safe_id(template_id: str) -> str:
    value = template_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value):
        raise ValueError("templateId 只能包含字母、数字、下划线和短横线。")
    return value


def validate_template(template: dict[str, Any]) -> None:
    """Validate the editable parts of a compiled template before saving."""
    if not isinstance(template, dict):
        raise ValueError("模板必须是 JSON 对象。")
    canvas = template.get("canvas") or {}
    try:
        width = float(canvas.get("width"))
        height = float(canvas.get("height"))
    except (TypeError, ValueError) as error:
        raise ValueError("模板缺少有效的画布宽高。") from error
    if width <= 0 or height <= 0:
        raise ValueError("画布宽高必须大于 0。")

    layers = template.get("layers")
    if not isinstance(layers, list) or not layers:
        raise ValueError("模板至少需要一个图层。")
    layer_ids: set[str] = set()
    for layer in layers:
        if not isinstance(layer, dict):
            raise ValueError("图层必须是 JSON 对象。")
        layer_id = str(layer.get("id", "")).strip()
        if not layer_id:
            raise ValueError("图层缺少 id。")
        if layer_id in layer_ids:
            raise ValueError(f"图层 id 重复：{layer_id}")
        layer_ids.add(layer_id)
        if layer.get("type") not in {"text", "image", "shape"}:
            raise ValueError(f"图层 {layer_id} 的 type 无效。")
        bbox = layer.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4:
            raise ValueError(f"图层 {layer_id} 的 bbox 必须是 [x, y, 宽, 高]。")
        try:
            left, top, box_width, box_height = (float(item) for item in bbox)
        except (TypeError, ValueError) as error:
            raise ValueError(f"图层 {layer_id} 的 bbox 必须是数字。") from error
        if box_width <= 0 or box_height <= 0:
            raise ValueError(f"图层 {layer_id} 的 bbox 宽高必须大于 0。")
        center_x = left + box_width / 2
        center_y = top + box_height / 2
        if not 0 <= center_x <= 1 or not 0 <= center_y <= 1:
            raise ValueError(f"图层 {layer_id} 的中心点不能超出画布。")
        try:
            int(layer.get("zIndex", 0))
            opacity = float(layer.get("opacity", 1))
            float(layer.get("rotation", 0))
        except (TypeError, ValueError) as error:
            raise ValueError(f"图层 {layer_id} 的层级/透明度/旋转必须是数字。") from error
        if not 0 <= opacity <= 1:
            raise ValueError(f"图层 {layer_id} 的透明度必须在 0 到 1 之间。")

    fields = template.get("fields")
    if not isinstance(fields, list) or not fields:
        raise ValueError("模板至少需要一个可填写字段。")
    field_keys: set[str] = set()
    for field in fields:
        if not isinstance(field, dict):
            raise ValueError("字段必须是 JSON 对象。")
        key = str(field.get("key", "")).strip()
        if not key or key in field_keys:
            raise ValueError("字段 key 不能为空或重复。")
        field_keys.add(key)

    decorations = template.get("decorations")
    if decorations is not None:
        if not isinstance(decorations, list):
            raise ValueError("decorations 必须是数组。")
        decoration_ids: set[str] = set()
        for item in decorations:
            if not isinstance(item, dict):
                raise ValueError("decorations 中的每一项必须是对象。")
            item_id = str(item.get("id", "")).strip()
            if not item_id or item_id in decoration_ids:
                raise ValueError("装饰 id 不能为空或重复。")
            decoration_ids.add(item_id)

    adjectives = (template.get("style") or {}).get("adjectives")
    if adjectives is not None:
        if not isinstance(adjectives, list) or len(adjectives) > 5:
            raise ValueError("style.adjectives 必须是最多 5 个形容词的数组。")
        if not all(str(item).strip() for item in adjectives):
            raise ValueError("style.adjectives 不能包含空值。")

    color = (template.get("background") or {}).get("color")
    if color and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(color)):
        raise ValueError("background.color 必须是 #rrggbb。")
    background = template.get("background") or {}
    texture = str(background.get("texture", "none"))
    if texture not in {"none", "paper", "linen", "concrete", "canvas", "grain"}:
        raise ValueError("background.texture 无效。")
    if background.get("textureIntensity") is not None:
        intensity = float(background.get("textureIntensity"))
        if not 0 <= intensity <= 0.45:
            raise ValueError("background.textureIntensity 必须在 0 到 0.45 之间。")
    if background.get("textureScale") is not None:
        scale = float(background.get("textureScale"))
        if not 0.5 <= scale <= 4:
            raise ValueError("background.textureScale 必须在 0.5 到 4 之间。")


def save_template(template: dict[str, Any], base_dir: Path,
                  template_id: str | None = None) -> dict[str, Any]:
    validate_template(template)
    canvas = template.get("canvas") or {}
    if not canvas.get("width") or not canvas.get("height"):
        raise ValueError("模板缺少画布宽高。")
    resolved_id = _safe_id(str(template_id or template.get("templateId") or ""))
    target_dir = base_dir / resolved_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "template.json"
    now = datetime.now(timezone.utc).isoformat()
    stored = normalize_template(json.loads(json.dumps(template)))
    stored["templateId"] = resolved_id
    background = stored.setdefault("background", {})
    background["texture"] = normalize_texture(background.get("texture", "none"))
    background["textureIntensity"] = normalize_intensity(
        background.get("textureIntensity", 0.12)
    )
    background["textureScale"] = normalize_scale(
        background.get("textureScale", 1.0)
    )
    stored["updatedAt"] = now
    stored.setdefault("createdAt", now)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(stored, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(target)
    return stored


def load_template(template_id: str, base_dir: Path) -> dict[str, Any]:
    safe_id = _safe_id(template_id)
    target = base_dir / safe_id / "template.json"
    if not target.is_file():
        raise FileNotFoundError(f"模板不存在：{safe_id}")
    return normalize_template(
        json.loads(target.read_text(encoding="utf-8"))
    )


def list_templates(base_dir: Path) -> list[dict[str, Any]]:
    if not base_dir.is_dir():
        return []
    summaries = []
    for target in base_dir.glob("*/template.json"):
        try:
            template = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        background = template.get("background") or {}
        summaries.append({
            "templateId": template.get("templateId", target.parent.name),
            "name": template.get("name", "未命名模板"),
            "canvas": template.get("canvas", {}),
            "fieldCount": len(template.get("fields", [])),
            "layerCount": len(template.get("layers", [])),
            "previewUrl": background.get("sourceUrl"),
            "backgroundColor": background.get("color"),
            "backgroundTexture": background.get("texture", "none"),
            "backgroundTextureIntensity": background.get("textureIntensity", 0.12),
            "backgroundTextureScale": background.get("textureScale", 1.0),
            "createdAt": template.get("createdAt"),
            "updatedAt": template.get("updatedAt"),
            "generationPrompt": template.get("generationPrompt", ""),
        })
    summaries.sort(key=lambda item: item.get("updatedAt") or "", reverse=True)
    return summaries


def delete_template(template_id: str, base_dir: Path) -> str:
    """Remove one user-parsed template and its cached preview files."""
    safe_id = _safe_id(template_id)
    root = base_dir.resolve()
    target_dir = (root / safe_id).resolve()
    if root not in target_dir.parents:
        raise ValueError("模板目录无效。")
    if not (target_dir / "template.json").is_file():
        raise FileNotFoundError(f"模板不存在：{safe_id}")
    shutil.rmtree(target_dir)
    return safe_id
