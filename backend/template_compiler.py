"""Compile reviewed poster analysis into a reusable template document."""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any


FIELD_LABELS = {
    "title": "主标题",
    "subtitle": "商品名",
    "productName": "商品名",
    "slogan": "口号",
    "intro": "商品介绍",
    "sellingPoint": "卖点",
    "price": "价格",
    "badge": "徽章",
    "footer": "底部说明",
    "colorBlock": "色块",
    "environmentBackground": "环境背景",
    "geometricPattern": "几何图案",
    "productSupport": "商品支撑物",
}


def _require_bbox(value: Any, owner: str) -> list[float]:
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError(f"{owner} 的 bbox 必须是 [x, y, width, height]。")
    bbox = [float(item) for item in value]
    if any(item < 0 or item > 1 for item in bbox):
        raise ValueError(f"{owner} 的 bbox 必须使用 0 到 1 的归一化坐标。")
    if bbox[2] <= 0 or bbox[3] <= 0:
        raise ValueError(f"{owner} 的 bbox 宽高必须大于 0。")
    if bbox[0] + bbox[2] > 1.000001 or bbox[1] + bbox[3] > 1.000001:
        raise ValueError(f"{owner} 的 bbox 不能超出画布。")
    return [round(item, 6) for item in bbox]


def _field_key(observation: dict[str, Any], index: int) -> str:
    explicit = observation.get("field", {}).get("key")
    if explicit:
        return str(explicit)
    role = str(observation.get("role") or observation.get("roleCandidate") or "")
    if role in FIELD_LABELS:
        return role
    return f"text_{index + 1}"


def _default_style(observation: dict[str, Any], bbox: list[float],
                   canvas: dict[str, Any]) -> dict[str, Any]:
    style = deepcopy(observation.get("style") or {})
    estimated_height = bbox[3] * float(canvas.get("height", 1440))
    style.setdefault("fontId", "sans")
    style.setdefault("fontSize", max(18, round(estimated_height * 0.58)))
    style.setdefault("referenceFontSize", style["fontSize"])
    style.setdefault("preserveReferenceFontSize", True)
    style.setdefault("fontWeight", 700)
    style.setdefault("color", "#222222")
    style.setdefault("textAlign", "left")
    style.setdefault(
        "writingMode",
        "vertical" if float(bbox[3]) > float(bbox[2]) * 1.6 else "horizontal",
    )
    return style


def _bbox_center(bbox: list[float]) -> tuple[float, float]:
    return (
        float(bbox[0]) + float(bbox[2]) / 2,
        float(bbox[1]) + float(bbox[3]) / 2,
    )


def _relative_position(decoration: dict[str, Any],
                       anchor: dict[str, Any]) -> str:
    decoration_bbox = decoration.get("bbox") or [0, 0, 0, 0]
    anchor_bbox = anchor.get("bbox") or [0, 0, 0, 0]
    decoration_x, decoration_y = _bbox_center(decoration_bbox)
    anchor_x, anchor_y = _bbox_center(anchor_bbox)
    dx = decoration_x - anchor_x
    dy = decoration_y - anchor_y
    horizontal_threshold = max(0.04, float(anchor_bbox[2]) * 0.2)
    vertical_threshold = max(0.06, float(anchor_bbox[3]) * 0.18)
    horizontal = (
        "左" if dx < -horizontal_threshold
        else "右" if dx > horizontal_threshold
        else ""
    )
    vertical = (
        "上" if dy < -vertical_threshold
        else "下" if dy > vertical_threshold
        else ""
    )
    if vertical == "上" and not horizontal:
        return "上方"
    if vertical == "下" and not horizontal:
        return "下方"
    if horizontal and not vertical:
        return f"{horizontal}侧"
    if horizontal and vertical:
        return f"{horizontal}{vertical}角"
    return "区域"


def _decoration_description(layer: dict[str, Any],
                            layers: list[dict[str, Any]],
                            metadata: dict[str, Any]) -> str:
    title = next(
        (
            item for item in layers
            if item.get("role") in {"title", "heroTitle"}
        ),
        None,
    )
    product = next(
        (item for item in layers if item.get("role") == "product"),
        None,
    )
    candidates = [item for item in (title, product) if item]
    anchor = None
    if candidates:
        decoration_x, decoration_y = _bbox_center(layer["bbox"])
        anchor = min(
            candidates,
            key=lambda item: (
                (_bbox_center(item["bbox"])[0] - decoration_x) ** 2
                + (_bbox_center(item["bbox"])[1] - decoration_y) ** 2
            ),
        )
    noun = (
        "点缀物"
        if "点缀" in str(metadata.get("function", ""))
        else "主装饰物"
        if layer.get("importance") == "primary"
        else "装饰物"
    )
    if anchor:
        label = "主标题" if anchor.get("role") in {"title", "heroTitle"} else "主物体"
        position = _relative_position(layer, anchor)
        if position == "区域":
            return f"{label}区域的{noun}"
        return f"{label}{position}的{noun}"
    center_x, center_y = _bbox_center(layer["bbox"])
    horizontal = "左" if center_x < 1 / 3 else "右" if center_x > 2 / 3 else ""
    vertical = "上" if center_y < 1 / 3 else "下" if center_y > 2 / 3 else ""
    if horizontal and vertical:
        position = f"{horizontal}{vertical}角"
    elif horizontal:
        position = f"{horizontal}侧"
    elif vertical:
        position = f"{vertical}方"
    else:
        position = "中央"
    return f"画面{position}的{noun}"


def normalize_template(template: dict[str, Any]) -> dict[str, Any]:
    """Repair legacy slots, source asset references, and implausible font sizes."""
    background = template.get("background")
    if isinstance(background, dict):
        background.setdefault("texture", "none")
        background.setdefault("textureIntensity", 0.12)
        background.setdefault("textureScale", 1.0)
    layers = template.get("layers") or []
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        if layer.get("role") == "colorBlock":
            style = layer.get("style") if isinstance(layer.get("style"), dict) else {}
            fill = str(
                layer.get("fill")
                or style.get("fill")
                or "#ffffff"
            )
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", fill):
                fill = "#ffffff"
            layer.update({
                "type": "shape",
                "shape": "rect",
                "fill": fill,
                "style": {**style, "shape": "rect", "fill": fill},
            })
            continue
        if layer.get("type") != "text":
            continue
        # Legacy templates may still contain the reference poster's copy.
        # Strip it on every load so it can never become generation content.
        layer["defaultText"] = ""
        style = layer.get("style")
        if not isinstance(style, dict):
            continue
        if style.get("reportedFontSize"):
            reference_size = int(style["reportedFontSize"])
            style["referenceFontSize"] = reference_size
            style["fontSize"] = reference_size
            style["fontSizeSource"] = "vision"
        style.setdefault(
            "referenceFontSize",
            style.get("fontSize", 40),
        )
        style.setdefault("preserveReferenceFontSize", True)
        bbox = layer.get("bbox") or [0, 0, 1, 1]
        style.setdefault(
            "writingMode",
            "vertical"
            if float(bbox[3]) > float(bbox[2]) * 1.6
            else "horizontal",
        )
    decoration_layers = [
        layer for layer in layers
        if isinstance(layer, dict) and layer.get("role") == "decoration"
    ]
    if decoration_layers:
        primary = max(
            decoration_layers,
            key=lambda item: float(item["bbox"][2]) * float(item["bbox"][3]),
        )
        for layer in decoration_layers:
            layer.setdefault(
                "importance",
                "primary" if layer is primary else "secondary",
            )
    existing = {
        str(item.get("id")): item
        for item in (template.get("decorations") or [])
        if isinstance(item, dict) and item.get("id")
    }
    used_ids = {
        str(layer.get("id"))
        for layer in layers
        if isinstance(layer, dict) and layer.get("role") != "decoration"
    }
    id_map: dict[str, str] = {}
    for index, layer in enumerate(decoration_layers, start=1):
        old_id = str(layer.get("id", ""))
        new_id = f"decoration_{index}"
        while new_id in used_ids:
            new_id = f"decoration_{index}_{len(used_ids) + 1}"
        used_ids.add(new_id)
        id_map[old_id] = new_id
        layer["id"] = new_id
        layer["sourceObservationId"] = new_id
    for constraint in template.get("constraints") or []:
        if not isinstance(constraint, dict):
            continue
        old_target = str(constraint.get("target", ""))
        if old_target in id_map:
            constraint["target"] = id_map[old_target]
    normalized = []
    for layer in decoration_layers:
        layer["assetId"] = None
        layer["slot"] = "decoration"
        layer_id = str(layer["id"])
        old_id = next(
            (key for key, value in id_map.items() if value == layer_id),
            layer_id,
        )
        metadata = existing.get(old_id, {})
        kind = str(metadata.get("kind", "")).strip()
        if not kind:
            kind = "装饰"
        layer["description"] = _decoration_description(layer, layers, metadata)
        normalized.append({
            "id": layer_id,
            "function": str(metadata.get("function", "装饰")).strip() or "装饰",
            "kind": kind,
        })
    template["decorations"] = normalized
    return template


def compile_analysis(analysis: dict[str, Any],
                     template_id: str = "template_001",
                     name: str = "未命名模板") -> dict[str, Any]:
    """Convert reviewed observations into a template without rendering a poster."""
    canvas = deepcopy(analysis.get("canvas") or {})
    if not canvas.get("width") or not canvas.get("height"):
        raise ValueError("PosterAnalysis 缺少画布宽高。")
    observations = analysis.get("observations")
    if not isinstance(observations, list) or not observations:
        raise ValueError("PosterAnalysis 至少需要一个观察元素。")

    fields: list[dict[str, Any]] = []
    layers: list[dict[str, Any]] = []
    constraints: list[dict[str, Any]] = []
    used_keys: set[str] = set()
    analysis_palette = (analysis.get("style") or {}).get("palette") or []

    for index, observation in enumerate(observations):
        if not isinstance(observation, dict):
            continue
        element_type = str(observation.get("type", "text"))
        role = str(observation.get("role") or observation.get("roleCandidate") or element_type)
        bbox = _require_bbox(observation.get("bbox"), str(observation.get("id", role)))
        layer_id = str(observation.get("id") or f"layer_{index + 1}")
        layer: dict[str, Any] = {
            "id": layer_id,
            "type": element_type,
            "role": role,
            "bbox": bbox,
            "rotation": float(observation.get("rotation", 0)),
            "zIndex": int(observation.get("zIndex", index + 1)),
            "opacity": float(observation.get("opacity", 1)),
            "sourceObservationId": observation.get("id"),
            "confidence": float(observation.get("confidence", 1.0)),
            "reviewRequired": bool(observation.get("reviewRequired", False)),
        }

        if role == "colorBlock":
            fill = str(
                observation.get("fill")
                or (observation.get("style") or {}).get("fill")
                or (analysis_palette[0] if analysis_palette else "#ffffff")
            )
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", fill):
                fill = "#ffffff"
            layer.update({
                "type": "shape",
                "shape": "rect",
                "fill": fill,
                "bindTo": None,
                "style": {"shape": "rect", "fill": fill},
            })
        elif element_type == "text":
            key = _field_key(observation, index)
            while key in used_keys:
                key = f"{key}_{index + 1}"
            used_keys.add(key)
            replaceable = observation.get("replaceable", True)
            layer["bindTo"] = key if replaceable else None
            layer["style"] = _default_style(observation, bbox, canvas)
            # A reference poster contributes layout and typography only. Its
            # original copy must never become a value for a later product.
            layer["defaultText"] = ""
            max_chars = int(observation.get("field", {}).get("maxChars", 60))
            if role == "title":
                max_chars = min(max_chars, 9)
            fields.append({
                "key": key,
                "label": observation.get("field", {}).get("label") or FIELD_LABELS.get(
                    role, observation.get("field", {}).get("label", "文本")
                ),
                "type": observation.get("field", {}).get("type", "text"),
                "required": bool(observation.get("field", {}).get("required", replaceable)),
                "maxChars": max_chars,
                "maxLines": int(observation.get("field", {}).get("maxLines", 3)),
                "replaceable": bool(replaceable),
            })
        elif element_type == "image":
            asset_id = observation.get("assetId") or observation.get("sourceAssetId")
            layer["assetId"] = asset_id
            layer["bindTo"] = "product" if role == "product" else None
            layer["opacity"] = float(observation.get("opacity", 1))
            layer["blur"] = int(observation.get("blur", 0))
            layer["flipX"] = bool(observation.get("flipX", False))
            layer["flipY"] = bool(observation.get("flipY", False))
            if role == "decoration":
                # Reference-poster pixels are intentionally not reused. Preserve
                # only the learned slot, then generate a new decoration when a
                # product poster is instantiated.
                layer["slot"] = "decoration"
                layer["description"] = str(
                    observation.get("description", "")
                ).strip()[:240]
                importance = str(observation.get("importance", "")).lower()
                if importance in {"primary", "secondary"}:
                    layer["importance"] = importance
                if not str(asset_id or "").startswith(
                    ("/generated/", "/decorations/", "/poster-design-static/")
                ):
                    layer["assetId"] = None
        elif element_type == "shape":
            layer["style"] = deepcopy(observation.get("style") or {})
        else:
            continue

        layers.append(layer)
        observation_constraints = observation.get("constraints") or {}
        constraints.append({
            "target": layer_id,
            "safeBBox": [round(float(v), 6) for v in observation_constraints.get(
                "safeBBox", bbox
            )],
            "minFontSize": int(observation_constraints.get("minFontSize", 18)),
            "maxFontSize": int(observation_constraints.get("maxFontSize", 220)),
            "allowWrap": bool(observation_constraints.get("allowWrap", True)),
            "allowMove": bool(observation_constraints.get("allowMove", False)),
            "priority": int(observation_constraints.get("priority", 10)),
        })

    decoration_layers = [
        layer for layer in layers if layer.get("role") == "decoration"
    ]
    if decoration_layers:
        primary = max(
            decoration_layers,
            key=lambda item: float(item["bbox"][2]) * float(item["bbox"][3]),
        )
        for layer in decoration_layers:
            layer.setdefault(
                "importance",
                "primary" if layer is primary else "secondary",
            )

    if not layers:
        raise ValueError("没有可编译的有效元素。")

    if not any(field.get("key") == "product" for field in fields):
        fields.insert(0, {
            "key": "product",
            "label": "商品图片",
            "type": "image",
            "required": True,
            "maxChars": 0,
            "maxLines": 0,
            "replaceable": True,
        })

    palette = analysis_palette
    source_background = analysis.get("background") or {}
    background = {
        "mode": "solid",
        "color": str(
            source_background.get("color")
            or (palette[0] if palette else "#f5f5f5")
        ),
        "texture": str(source_background.get("texture", "none")),
        "textureIntensity": float(
            source_background.get("textureIntensity", 0.12)
        ),
        "textureScale": float(source_background.get("textureScale", 1.0)),
    }
    result = {
        "schemaVersion": 1,
        "templateId": template_id,
        "name": name,
        "canvas": canvas,
        "style": deepcopy(analysis.get("style") or {}),
        "decorations": [],
        "background": background,
        "fields": fields,
        "layers": layers,
        "constraints": constraints,
        "source": {
            "analysisId": analysis.get("analysisId"),
            "imageId": analysis.get("imageId"),
        },
    }
    return normalize_template(result)
