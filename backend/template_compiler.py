"""Compile reviewed poster analysis into a reusable template document."""

from __future__ import annotations

import math
import re
from copy import deepcopy
from typing import Any

from color_utils import (
    color_distance,
    distinct_color_from_background,
    most_contrasting_color,
    rgb_tuple,
)
from layer_priority import LAYER_PRIORITY_VERSION, apply_layer_priority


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
    "geometricPattern": "几何图案",
    "logo": "品牌/Logo",
}

ROLE_ALIASES = {
    "colorblock": "colorBlock",
    "color-block": "colorBlock",
    "color_block": "colorBlock",
    "colourblock": "colorBlock",
    "geometricpattern": "geometricPattern",
    "geometric-pattern": "geometricPattern",
}
GENERATED_IMAGE_ROLES = {"decoration", "geometricPattern"}
EDITOR_ASSET_PREFIXES = (
    "/generated/editor_assets/",
    "/decorations/",
    "/poster-design-static/",
)


def normalize_role(value: Any) -> str:
    role = str(value or "").strip()
    if not role:
        return ""
    return ROLE_ALIASES.get(role.lower(), role)


def _product_reference_color(template: dict[str, Any]) -> str:
    background_color = str(
        (template.get("background") or {}).get("color") or "#f5f5f5"
    )
    style = template.get("style")
    if not isinstance(style, dict):
        style = {}
        template["style"] = style
    palette = style.get("palette") if isinstance(style.get("palette"), list) else []
    preferred = str(style.get("productColor") or "")
    if (
        rgb_tuple(preferred) is None
        or color_distance(preferred, background_color) < 28
    ):
        preferred = most_contrasting_color(palette, background_color)
    if not preferred:
        preferred = "#888888"
    preferred = distinct_color_from_background(preferred, background_color)
    style["productColor"] = preferred
    return preferred


def _require_bbox(
    value: Any,
    owner: str,
    canvas: dict[str, Any] | None = None,
) -> list[float]:
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError(f"{owner} 的 bbox 必须是 [x, y, width, height]。")
    bbox = [float(item) for item in value]
    if not all(math.isfinite(item) for item in bbox):
        raise ValueError(f"{owner} 的 bbox 必须是有限数字。")
    if bbox[2] <= 0 or bbox[3] <= 0:
        raise ValueError(f"{owner} 的 bbox 宽高必须大于 0。")
    normalized_like = (
        max(abs(item) for item in bbox) <= 2.000001
        and bbox[2] <= 1.500001
        and bbox[3] <= 1.500001
    )
    if not normalized_like:
        if (
            all(0 <= item <= 100 for item in bbox)
            and bbox[0] + bbox[2] <= 100.000001
            and bbox[1] + bbox[3] <= 100.000001
        ):
            bbox = [item / 100 for item in bbox]
        else:
            width = float((canvas or {}).get("width") or 1080)
            height = float((canvas or {}).get("height") or 1440)
            bbox = [
                bbox[0] / width,
                bbox[1] / height,
                bbox[2] / width,
                bbox[3] / height,
            ]
    center_x = bbox[0] + bbox[2] / 2
    center_y = bbox[1] + bbox[3] / 2
    if not 0 <= center_x <= 1.000001 or not 0 <= center_y <= 1.000001:
        raise ValueError(f"{owner} 的 bbox 中心点不能超出画布。")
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
    background_color = str(
        (template.get("background") or {}).get("color") or "#f5f5f5"
    )
    product_reference_color = _product_reference_color(template)
    layers = template.get("layers") or []
    fields = template.get("fields")
    if not isinstance(fields, list):
        fields = []
        template["fields"] = fields
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        layer["role"] = normalize_role(layer.get("role"))
        if layer.get("role") == "colorBlock":
            style = layer.get("style") if isinstance(layer.get("style"), dict) else {}
            fill = str(
                layer.get("fill")
                or style.get("fill")
                or product_reference_color
            )
            if (
                rgb_tuple(fill) is None
                or color_distance(fill, background_color) < 28
            ):
                fill = product_reference_color
            layer.update({
                "type": "shape",
                "shape": "rect",
                "fill": fill,
                "style": {**style, "shape": "rect", "fill": fill},
            })
            continue
        if (
            layer.get("role") == "logo"
            and layer.get("type") == "image"
            and not str(layer.get("assetId") or layer.get("src") or "").startswith(
                ("/generated/", "/decorations/", "/poster-design-static/")
            )
        ):
            bbox = layer.get("bbox") or [0, 0, 0.2, 0.1]
            canvas_height = float((template.get("canvas") or {}).get("height", 1440))
            estimated_size = max(12, round(float(bbox[3]) * canvas_height * 0.55))
            layer.update({
                "type": "text",
                "bindTo": "logo",
                "defaultText": "",
                "style": {
                    **(layer.get("style") if isinstance(layer.get("style"), dict) else {}),
                    "fontId": "sans",
                    "fontSize": estimated_size,
                    "referenceFontSize": estimated_size,
                    "fontSizeSource": "estimated-from-bbox",
                    "preserveReferenceFontSize": True,
                    "fontWeight": 700,
                    "color": "#222222",
                    "textAlign": "center",
                    "writingMode": "horizontal",
                },
            })
            if not any(str(field.get("key")) == "logo" for field in fields if isinstance(field, dict)):
                fields.append({
                    "key": "logo",
                    "label": "品牌/Logo",
                    "type": "text",
                    "required": True,
                    "maxChars": 24,
                    "maxLines": 1,
                    "replaceable": True,
                })
            continue
        if layer.get("type") != "text":
            continue
        # Legacy templates may still contain the reference poster's copy.
        # Strip legacy copy unless the user explicitly edited this default text.
        if not layer.get("defaultTextEdited"):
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
        writing_mode = str(style.get("writingMode", "")).strip().lower()
        if writing_mode in {"horizontal", "vertical"}:
            style.setdefault("writingModeSource", "vision")
        elif style.get("writingModeSource") != "manual":
            style["writingModeSource"] = "inferred"
            style["writingMode"] = (
                "vertical"
                if float(bbox[3]) > float(bbox[2]) * 1.6
                else "horizontal"
            )
    decoration_layers = [
        layer for layer in layers
        if isinstance(layer, dict) and layer.get("role") in GENERATED_IMAGE_ROLES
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
        if (
            isinstance(layer, dict)
            and layer.get("role") not in GENERATED_IMAGE_ROLES
        )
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
        source_asset = str(layer.get("assetId") or layer.get("src") or "")
        if not source_asset.startswith(EDITOR_ASSET_PREFIXES):
            layer["assetId"] = None
            layer.pop("src", None)
        layer["slot"] = "decoration"
        layer_id = str(layer["id"])
        old_id = next(
            (key for key, value in id_map.items() if value == layer_id),
            layer_id,
        )
        metadata = existing.get(old_id, {})
        kind = str(metadata.get("kind", "")).strip()
        if not kind:
            kind = (
                "几何图案"
                if layer.get("role") == "geometricPattern"
                else "装饰"
            )
        layer["description"] = _decoration_description(layer, layers, metadata)
        normalized.append({
            "id": layer_id,
            "function": str(
                metadata.get(
                    "function",
                    "版式几何装饰"
                    if layer.get("role") == "geometricPattern"
                    else "装饰",
                )
            ).strip() or "装饰",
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
    analysis_meta = analysis.get("analysisMeta")
    raw_priority_version = (
        analysis_meta.get("layerPriorityVersion")
        if isinstance(analysis_meta, dict)
        else 0
    )
    try:
        priority_version = int(raw_priority_version or 0)
    except (TypeError, ValueError):
        priority_version = 0
    if (
        isinstance(analysis_meta, dict)
        and priority_version >= LAYER_PRIORITY_VERSION
        and not analysis_meta.get("layerOrderCustomized")
    ):
        observations = deepcopy(observations)
        apply_layer_priority(observations)

    fields: list[dict[str, Any]] = []
    layers: list[dict[str, Any]] = []
    constraints: list[dict[str, Any]] = []
    used_keys: set[str] = set()
    analysis_palette = (analysis.get("style") or {}).get("palette") or []

    for index, observation in enumerate(observations):
        if not isinstance(observation, dict):
            continue
        element_type = str(observation.get("type", "text"))
        role = normalize_role(
            observation.get("role") or observation.get("roleCandidate") or element_type
        )
        bbox = _require_bbox(
            observation.get("bbox"),
            str(observation.get("id", role)),
            canvas,
        )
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
            if isinstance(observation.get("crop"), dict):
                layer["crop"] = deepcopy(observation["crop"])
            if role in GENERATED_IMAGE_ROLES:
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
                    EDITOR_ASSET_PREFIXES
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
        layer for layer in layers if layer.get("role") in GENERATED_IMAGE_ROLES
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
