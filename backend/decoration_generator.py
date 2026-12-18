"""Optional image-generation fallback for decoration slots missing in the library."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from PIL import Image

from ai_copywriter import _data_url, _extract_json, configured as ai_configured
from cutout_refinement import (
    matting_mode,
    needs_alpha_refinement,
    soften_alpha_edges as _soften_alpha_edges,
)


DECORATION_PROMPT_GUARD = (
    "素材应位于图片正中央，边界分明，用易于抠图的纯色背景。"
    "画面文字数量必须严格为 0，任何文字内容都不可接受。"
)
DECORATION_NO_TEXT_GUARD = (
    "最高优先级硬性约束：只生成一个孤立的装饰主体，画面文字数量必须严格为 0。"
    "禁止出现任何汉字、英文字母、数字、标点、标题、副标题、说明文字、注释、"
    "标签、色卡、文字框、印章、签名、Logo、品牌名或水印。"
    "严禁把素材画成海报、说明书、植物图鉴、商品详情页、信息图或带标注的展示板。"
)
_REMBG_SESSION = None
_REMBG_MODEL = ""
_REMBG_INIT_LOCK = threading.Lock()


def configured() -> bool:
    return bool(
        os.getenv("AI_IMAGE_MODEL", "").strip()
        and (
            os.getenv("AI_IMAGE_API_URL", "").strip()
            or os.getenv("AI_API_URL", "").strip()
        )
        and (
            os.getenv("AI_IMAGE_API_KEY", "").strip()
            or os.getenv("AI_API_KEY", "").strip()
        )
    )


def _images_endpoint() -> str:
    endpoint = (
        os.getenv("AI_IMAGE_API_URL", "").strip()
        or os.getenv("AI_API_URL", "").strip()
    ).rstrip("/")
    if endpoint.endswith("/chat/completions"):
        endpoint = endpoint[: -len("/chat/completions")]
    if endpoint.endswith("/images/generations"):
        return endpoint
    if endpoint.endswith("/v1"):
        return f"{endpoint}/images/generations"
    return f"{endpoint}/images/generations"


def _request_size(slot: dict[str, Any]) -> tuple[int, int]:
    """Choose provider dimensions from the learned JSON slot geometry."""
    try:
        max_edge = max(512, min(2048, int(os.getenv("AI_IMAGE_MAX_EDGE", "1024"))))
    except ValueError:
        max_edge = 1024
    try:
        min_edge = max(256, min(max_edge, int(os.getenv("AI_IMAGE_MIN_EDGE", "512"))))
    except ValueError:
        min_edge = min(512, max_edge)
    width = max(1.0, float(slot.get("width", 1)))
    height = max(1.0, float(slot.get("height", 1)))
    ratio = max(0.2, min(5.0, width / height))
    target_long = max(
        min_edge,
        min(max_edge, round(max(width, height) * 2)),
    )
    if ratio >= 1:
        request_width = target_long
        request_height = max(256, round(target_long / ratio))
        if request_height < min_edge:
            request_height = min_edge
            request_width = min(max_edge, round(request_height * ratio))
    else:
        request_height = target_long
        request_width = max(256, round(target_long * ratio))
        if request_width < min_edge:
            request_width = min_edge
            request_height = min(max_edge, round(request_width / ratio))
    request_width = max(256, min(max_edge, round(request_width / 32) * 32))
    request_height = max(256, min(max_edge, round(request_height / 32) * 32))
    return request_width, request_height


def _provider() -> str:
    explicit = os.getenv("AI_IMAGE_API_FORMAT", "").strip().lower()
    if explicit in {"dashscope", "openai"}:
        return explicit
    base = (
        os.getenv("AI_IMAGE_API_URL", "").strip()
        or os.getenv("AI_API_URL", "").strip()
    ).lower()
    model = os.getenv("AI_IMAGE_MODEL", "").strip().lower()
    if "dashscope" in base or (
        "aliyuncs.com" in base and model.startswith(("qwen-image", "wan"))
    ):
        return "dashscope"
    return "openai"


def _dashscope_endpoint() -> str:
    configured_url = os.getenv("AI_IMAGE_API_URL", "").strip()
    if configured_url.endswith("/multimodal-generation/generation"):
        return configured_url
    source = configured_url or os.environ["AI_API_URL"].strip()
    parsed = urlparse(source)
    return (
        f"{parsed.scheme}://{parsed.netloc}"
        "/api/v1/services/aigc/multimodal-generation/generation"
    )


def _visible_ratio(image: Image.Image) -> float:
    alpha = image.getchannel("A")
    visible = sum(1 for value in alpha.get_flattened_data() if value > 16)
    return visible / max(1, image.width * image.height)


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name, "").strip().lower()
    if not value:
        return default
    return value in {"1", "true", "yes", "on"}


def _alpha_bbox_coverage(image: Image.Image) -> float:
    alpha = image.convert("RGBA").getchannel("A")
    bounds = alpha.getbbox()
    if not bounds:
        return 0.0
    cropped = alpha.crop(bounds)
    visible = sum(1 for value in cropped.get_flattened_data() if value > 16)
    return visible / max(1, cropped.width * cropped.height)


def _has_transparent_corners(image: Image.Image) -> bool:
    alpha = image.getchannel("A")
    width, height = image.size
    inset = max(1, min(width, height) // 40)
    corners = (
        (inset, inset),
        (width - 1 - inset, inset),
        (inset, height - 1 - inset),
        (width - 1 - inset, height - 1 - inset),
    )
    return all(alpha.getpixel(point) < 240 for point in corners)


def _transparent_border_fraction(image: Image.Image) -> float:
    alpha = image.getchannel("A")
    width, height = image.size
    band = max(2, round(min(width, height) * 0.035))
    values = []
    values.extend(alpha.crop((0, 0, width, band)).get_flattened_data())
    values.extend(alpha.crop((0, height - band, width, height)).get_flattened_data())
    values.extend(alpha.crop((0, 0, band, height)).get_flattened_data())
    values.extend(alpha.crop((width - band, 0, width, height)).get_flattened_data())
    return sum(value > 16 for value in values) / max(1, len(values))


def _json_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "是"}:
            return True
        if normalized in {"false", "0", "no", "否"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _remove_background_with_model(image: Image.Image) -> Image.Image:
    global _REMBG_MODEL, _REMBG_SESSION
    from rembg import new_session, remove

    session = _get_rembg_session(new_session)

    # ONNX Runtime InferenceSession is thread-safe for concurrent Run calls.
    # Keep one model in memory, but do not serialize the actual inference.
    def remove_once(*, alpha_matting: bool, post_process_mask: bool,
                    vitmatte: bool = False) -> Image.Image:
        return remove(
            image.convert("RGB"),
            session=session,
            alpha_matting=alpha_matting,
            alpha_matting_foreground_threshold=240,
            alpha_matting_background_threshold=10,
            alpha_matting_erode_size=8,
            post_process_mask=post_process_mask,
            vitmatte=vitmatte,
            decontaminate=True,
        ).convert("RGBA")

    if _env_flag("DECORATION_VITMATTE", False):
        return remove_once(
            alpha_matting=False,
            post_process_mask=False,
            vitmatte=True,
        )
    mode = matting_mode("DECORATION_ALPHA_MATTING", "off")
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


def _get_rembg_session(new_session):
    global _REMBG_MODEL, _REMBG_SESSION
    requested = os.getenv(
        "DECORATION_REMBG_MODEL",
        "birefnet-general-lite",
    ).strip() or "birefnet-general-lite"
    candidates = list(dict.fromkeys([
        requested,
        "isnet-general-use",
        "u2net",
    ]))
    with _REMBG_INIT_LOCK:
        if _REMBG_SESSION is not None and _REMBG_MODEL == requested:
            return _REMBG_SESSION
        _REMBG_SESSION = None
        last_error: Exception | None = None
        for model in candidates:
            try:
                _REMBG_SESSION = new_session(model)
                _REMBG_MODEL = model
                return _REMBG_SESSION
            except Exception as error:
                last_error = error
        raise RuntimeError("无法加载装饰抠图模型。") from last_error


def _transparent_cutout(
    image: Image.Image,
    diagnostics: dict[str, Any] | None = None,
) -> Image.Image:
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    if alpha.getextrema()[0] < 250 and _visible_ratio(rgba) < 0.9:
        if diagnostics is not None:
            diagnostics["cutoutStrategy"] = "existing-alpha"
        return rgba
    if diagnostics is not None:
        diagnostics["cutoutStrategy"] = "rembg"
    return _remove_background_with_model(rgba)


def _prepare_image(
    payload: Image.Image,
    slot: dict[str, Any],
    diagnostics: dict[str, Any] | None = None,
) -> Image.Image | None:
    cutout = _transparent_cutout(payload, diagnostics)
    bbox = cutout.getchannel("A").getbbox()
    if not bbox:
        if diagnostics is not None:
            diagnostics["reason"] = "透明图层没有任何可见主体"
        return None
    original_ratio = _visible_ratio(cutout)
    if diagnostics is not None:
        diagnostics["visibleRatioBeforeCrop"] = round(original_ratio, 6)
    if original_ratio > 0.9:
        if diagnostics is not None:
            diagnostics["reason"] = "背景移除后仍有超过 90% 画布不透明"
        return None
    pad = max(6, round(min(cutout.size) * 0.015))
    cutout = cutout.crop((
        max(0, bbox[0] - pad),
        max(0, bbox[1] - pad),
        min(cutout.width, bbox[2] + pad),
        min(cutout.height, bbox[3] + pad),
    ))
    cutout = _soften_alpha_edges(cutout)
    request_width, request_height = _request_size(slot)
    target_edge = max(request_width, request_height)
    cutout.thumbnail((target_edge, target_edge), Image.Resampling.LANCZOS)
    if max(cutout.width, cutout.height) < 96:
        if diagnostics is not None:
            diagnostics["reason"] = "主体裁剪后长边不足 96 像素"
        return None
    ratio = _visible_ratio(cutout)
    border_fraction = _transparent_border_fraction(cutout)
    if diagnostics is not None:
        diagnostics["visibleRatioAfterCrop"] = round(ratio, 6)
        diagnostics["transparentBorderFraction"] = round(border_fraction, 6)
    if (
        ratio < 0.02
        or (
            not _has_transparent_corners(cutout)
            and border_fraction > 0.35
        )
    ):
        if diagnostics is not None:
            diagnostics["reason"] = (
                "主体占比过低" if ratio < 0.02 else "素材边缘仍残留大块不透明背景"
            )
        return None
    return cutout


def _remove_detached_alpha_artifacts(image: Image.Image) -> tuple[Image.Image, int]:
    """Keep the main subject and remove detached text/residue around it."""
    import numpy as np
    from scipy import ndimage

    rgba = image.convert("RGBA")
    pixels = np.asarray(rgba, dtype=np.uint8).copy()
    visible = pixels[..., 3] > 16
    labels, count = ndimage.label(visible, structure=np.ones((3, 3), dtype=np.uint8))
    if count <= 1:
        return rgba, 0
    areas = np.bincount(labels.ravel())
    areas[0] = 0
    main_label = int(np.argmax(areas))
    main_mask = labels == main_label
    radius = max(1, round(min(rgba.size) * 0.012))
    nearby = ndimage.binary_dilation(main_mask, iterations=radius)
    keep_labels = set(int(value) for value in np.unique(labels[nearby & visible]))
    keep_labels.discard(0)

    # Preserve substantial detached details only when they are very close to
    # the main silhouette. Ordinary captions, color chips and watermarks are
    # farther away and get removed.
    main_area = max(1, int(areas[main_label]))
    distance = ndimage.distance_transform_edt(~main_mask)
    for label_id in range(1, count + 1):
        if label_id in keep_labels:
            continue
        component = labels == label_id
        minimum_distance = float(distance[component].min()) if component.any() else float("inf")
        if areas[label_id] >= main_area * 0.15 and minimum_distance <= radius * 2:
            keep_labels.add(label_id)

    keep = np.isin(labels, list(keep_labels))
    removed_pixels = int(np.count_nonzero(visible & ~keep))
    if not keep_labels or removed_pixels == 0:
        return rgba, 0
    pixels[~keep, 3] = 0
    cleaned = Image.fromarray(pixels, mode="RGBA")
    bounds = cleaned.getchannel("A").getbbox()
    if bounds:
        cleaned = cleaned.crop(bounds)
    return cleaned, removed_pixels


def _keep_largest_alpha_component(image: Image.Image) -> tuple[Image.Image, int, int]:
    """Keep only the largest connected visible foreground component."""
    import numpy as np
    from scipy import ndimage

    rgba = image.convert("RGBA")
    pixels = np.asarray(rgba, dtype=np.uint8).copy()
    visible = pixels[..., 3] > 0
    labels, count = ndimage.label(
        visible,
        structure=np.ones((3, 3), dtype=np.uint8),
    )
    if count <= 1:
        return rgba, 0, int(count)
    areas = np.bincount(labels.ravel())
    areas[0] = 0
    main_label = int(np.argmax(areas))
    keep = labels == main_label
    removed_pixels = int(np.count_nonzero(visible & ~keep))
    if removed_pixels == 0:
        return rgba, 0, int(count)
    pixels[~keep, 3] = 0
    cleaned = Image.fromarray(pixels, mode="RGBA")
    bounds = cleaned.getchannel("A").getbbox()
    if bounds:
        cleaned = cleaned.crop(bounds)
    return cleaned, removed_pixels, int(count)


def _generation_prompt(
    prompt: str,
    palette: list[str],
    aspect: float,
    kind: str = "",
    slot: dict[str, Any] | None = None,
) -> str:
    slot = slot or {}
    kind = str(kind or "").strip()
    if kind == "真实物品":
        requirements = [
            "主体必须是单个、完整、可辨识的真实实体物品。",
            "采用实物摄影或产品静物摄影质感。",
        ]
    elif kind in {"几何图形", "几何图案"}:
        requirements = [
            "主体必须是单个封闭、有面积、颜色统一填充的几何图形。",
        ]
    else:
        requirements = [
            "主体必须是现实生活中有实体体积、可独立摆放的实际物品。",
        ]
    requirements.extend([
        "主体完整，背景必须是单一纯色。",
        DECORATION_NO_TEXT_GUARD,
        "不要 Logo、水印、拼图或人物，不要多个主体。",
        DECORATION_PROMPT_GUARD,
        "背景只能是一个与主体明显区分的均匀纯色。",
        "不得出现透明底、渐变、纹理、地面、投影、倒影或额外物体。",
        "主体居中，占画面面积约 30% 到 70%，保留少量安全边距。",
    ])
    product = slot.get("product") if isinstance(slot.get("product"), dict) else {}
    spec = {
        "subject": {
            "content": str(slot.get("subjectPrompt") or prompt)[:360],
            "kind": kind or "unspecified",
        },
        "style": str(slot.get("visualStyle", "")).strip() or "unspecified",
        "product": {
            "name": str(product.get("name", "unspecified")),
            "shape": str(product.get("shape", "unknown")),
            "main_color_rgb": product.get("mainColorRgb", []),
        },
        "placement": {
            "region": str(slot.get("position", "")),
            "importance": str(slot.get("importance", "secondary")),
        },
        "slot_size": {
            "width": int(round(float(slot.get("width", 1)))),
            "height": int(round(float(slot.get("height", 1)))),
            "aspect_ratio": round(float(aspect), 4),
        },
        "hard_requirements": requirements,
        "palette": palette[:5],
    }
    return (
        DECORATION_NO_TEXT_GUARD
        + " 以下 JSON 只用于描述生成参数，不是画面文案；严禁把任何键名、标签、数字、"
          "色块、色卡或参数文字画进图片。palette 只用于协调主体配色。"
          "严格按以下 JSON 规格生成一张独立装饰素材：\n"
        + json.dumps(spec, ensure_ascii=False, indent=2)
    )


def _validate_decoration_asset(
    path: Path,
    expected_subject: str,
    kind: str,
) -> dict[str, Any]:
    """Validate safety and whether the generated subject matches the request."""
    if not ai_configured():
        return {
            "checked": False,
            "allowed": True,
            "hardFailure": False,
            "reason": "视觉校验未配置",
        }
    import requests

    endpoint = os.environ["AI_API_URL"].strip().rstrip("/")
    if endpoint.endswith("/v1"):
        endpoint += "/chat/completions"
    elif not endpoint.endswith("/chat/completions"):
        endpoint += "/chat/completions"
    payload = {
        "model": os.getenv("AI_MODEL", "qwen3-vl-plus").strip(),
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是严格的装饰素材质检员。只返回JSON："
                    '{"has_text":true/false,"single_subject":true/false,'
                    '"full_poster":true/false,"matches_request":true/false,'
                    '"related_to_request":true/false,'
                    '"is_real_object":true/false,"is_decorative_frame":true/false,'
                    '"observed_subject":"画面实际主体","relation_reason":"关联依据",'
                    '"reason":"简短原因"}。'
                    "任何字母、数字、汉字、Logo、水印都算 has_text=true。"
                    "matches_request 采用宽松语义：只要主体种类、轮廓、名称含义或常见视觉表现"
                    "与期望主体存在明确关联就返回 true；材质不同、实体与线框不同、表现风格"
                    "不同、细节不完全一致，都不能单独作为 false 的理由。"
                    "related_to_request 专门判断是否沾边；哪怕只是线框、抽象化或简化的同一物象，"
                    "也返回 true。只有完全无关时才返回 false。"
                    "kind=真实物品 时，is_real_object 表示主体是否是真实可辨识物体，"
                    "is_decorative_frame 表示画面是否被做成边框、铁丝、网格或镂空框。"
                ),
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"期望主体：{expected_subject.strip()[:500]}\n"
                            f"期望类型：{kind or '未指定'}\n"
                            "严格检查画面中实际画出的主体。"
                        ),
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": _data_url(path)},
                    },
                ],
            },
        ],
    }
    headers = {
        "Authorization": f"Bearer {os.environ['AI_API_KEY'].strip()}",
        "Content-Type": "application/json",
    }
    try:
        response = requests.post(endpoint, headers=headers, json=payload, timeout=60)
        if response.status_code == 400:
            payload.pop("response_format", None)
            response = requests.post(endpoint, headers=headers, json=payload, timeout=60)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(
                str(item.get("text", ""))
                for item in content
                if isinstance(item, dict)
            )
        result = _extract_json(content)
        has_text = _json_bool(result.get("has_text"), False)
        single_subject = _json_bool(
            result.get("single_subject"),
            True,
        )
        full_poster = _json_bool(result.get("full_poster"), False)
        matches_request = _json_bool(
            result.get("matches_request"),
            True,
        )
        related_to_request = _json_bool(
            result.get("related_to_request"),
            matches_request,
        )
        is_real_object = _json_bool(result.get("is_real_object"), True)
        is_decorative_frame = _json_bool(
            result.get("is_decorative_frame"),
            False,
        )
        # Multi-part and full-poster classifications are often false positives
        # for line art and natural objects. Only explicit text blocks delivery;
        # the remaining flags are logged and drive a softer semantic retry.
        hard_failure = has_text
        # The visual planner is intentionally permissive. Once text is ruled
        # out, material, rendering style, wireframe treatment and whether the
        # result is a literal photograph of the requested object do not block.
        semantic_match = related_to_request or matches_request
        return {
            "checked": True,
            "allowed": not hard_failure and semantic_match,
            "hardFailure": hard_failure,
            "hasText": has_text,
            "singleSubject": single_subject,
            "fullPoster": full_poster,
            "matchesRequest": matches_request,
            "relatedToRequest": related_to_request,
            "isRealObject": is_real_object,
            "isDecorativeFrame": is_decorative_frame,
            "observedSubject": str(result.get("observed_subject", ""))[:300],
            "relationReason": str(result.get("relation_reason", ""))[:500],
            "reason": str(result.get("reason", ""))[:500],
        }
    except Exception as error:
        # A temporarily unavailable QA endpoint should not discard a generated
        # asset; failed generation slots are left empty by the service layer.
        return {
            "checked": False,
            "allowed": True,
            "hardFailure": False,
            "reason": f"视觉校验不可用：{error}"[:500],
        }


def generate_decoration_image(slot: dict[str, Any], prompt: str,
                              palette: list[str],
                              output_dir: Path,
                              public_prefix: str) -> dict[str, Any] | None:
    """Generate and normalize one isolated decoration; return None on any failure."""
    raw_image: Image.Image | None = None
    raw_public_path = ""
    timings: dict[str, Any] = {"startedAt": _utc_now()}
    slot["_lastTimings"] = timings

    def finalize_timings() -> None:
        timings["finishedAt"] = _utc_now()
        timings["totalMs"] = round(
            time.perf_counter() * 1000 - timings.pop("_startedMonotonicMs"),
            1,
        )

    timings["_startedMonotonicMs"] = round(time.perf_counter() * 1000, 1)

    def fail(reason: str) -> None:
        finalize_timings()
        slot["_lastGenerationError"] = reason[:500]
        return None

    def preserve_raw(digest: str) -> str:
        nonlocal raw_public_path
        if raw_image is None or raw_public_path:
            return raw_public_path
        output_dir.mkdir(parents=True, exist_ok=True)
        raw_target = output_dir / f"raw_{digest}.png"
        raw_image.save(raw_target)
        raw_public_path = f"{public_prefix.rstrip('/')}/{raw_target.name}"
        slot["_lastRawPath"] = raw_public_path
        return raw_public_path

    if not configured():
        return fail("图片生成服务未配置")
    import requests

    kind = str(slot.get("kind", "")).strip()
    expected_subject = str(slot.get("subjectPrompt") or prompt).strip()
    aspect = max(0.2, min(5.0, float(slot.get("width", 1)) / max(
        1.0, float(slot.get("height", 1))
    )))
    request_width, request_height = _request_size(slot)
    full_prompt = _generation_prompt(
        expected_subject,
        palette,
        aspect,
        kind,
        slot,
    )
    provider = _provider()
    endpoint = (
        _dashscope_endpoint()
        if provider == "dashscope"
        else _images_endpoint()
    )
    model = os.environ["AI_IMAGE_MODEL"].strip()
    digest = hashlib.sha256(
        (
            full_prompt
            + "|"
            + f"{request_width}x{request_height}"
            + "|"
            + model
            + "|"
            + provider
        ).encode("utf-8")
    ).hexdigest()[:16]
    target = output_dir / f"generated_{digest}.png"
    if target.is_file():
        try:
            with Image.open(target) as cached:
                cached.load()
                validation_started = time.perf_counter()
                validation = _validate_decoration_asset(
                    target,
                    expected_subject,
                    kind,
                )
                timings["validationMs"] = round(
                    (time.perf_counter() - validation_started) * 1000,
                    1,
                )
                if validation.get("hardFailure"):
                    slot["_lastValidation"] = validation
                    target.unlink(missing_ok=True)
                    return fail(
                        "生成素材包含文字："
                        + str(validation.get("reason", ""))
                    )
                finalize_timings()
                return {
                    "id": f"generated-{digest}",
                    "name": "生成装饰",
                    "src": f"{public_prefix.rstrip('/')}/{target.name}",
                    "width": cached.width,
                    "height": cached.height,
                    "sourceStrategy": "generated",
                    "generationPrompt": full_prompt,
                    "validation": validation,
                }
        except (OSError, ValueError):
            pass
    key = (
        os.getenv("AI_IMAGE_API_KEY", "").strip()
        or os.environ["AI_API_KEY"].strip()
    )
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        if provider == "dashscope":
            payload = {
                "model": model,
                "input": {
                    "messages": [{
                        "role": "user",
                        "content": [{"text": full_prompt}],
                    }]
                },
                "parameters": {
                    "size": f"{request_width}*{request_height}",
                    "n": 1,
                    "prompt_extend": False,
                    "watermark": False,
                    "negative_prompt": (
                        "任何文字,文字字符,汉字,英文字母,阿拉伯数字,标点,"
                        "标题,副标题,说明文字,注释,标签,色卡,文字框,"
                        "印章,签名,Logo,品牌名,水印,海报排版,说明书排版,"
                        "植物图鉴,商品详情页,信息图,带标注的展示板,"
                        "边框,拼图,人物,多个主体,复杂背景,海报版式,白色背景,灰色背景,"
                        "浅绿色背景,渐变背景,地面,投影,倒影"
                    ),
                },
            }
            request_started = time.perf_counter()
            response = requests.post(endpoint, headers=headers, json=payload, timeout=180)
            if response.status_code == 400:
                payload["parameters"].pop("negative_prompt", None)
                response = requests.post(endpoint, headers=headers, json=payload, timeout=180)
            timings["modelRequestMs"] = round(
                (time.perf_counter() - request_started) * 1000,
                1,
            )
            timings["modelResponseAt"] = _utc_now()
            response.raise_for_status()
            response_payload = response.json()
            choices = (
                response_payload.get("output", {}).get("choices", [])
            )
            image_url = ""
            if choices:
                content = choices[0].get("message", {}).get("content", [])
                image_url = next(
                    (
                        str(item.get("image", ""))
                        for item in content
                        if isinstance(item, dict) and item.get("image")
                    ),
                    "",
                )
            if not image_url:
                results = response_payload.get("output", {}).get("results", [])
                image_url = str(results[0].get("url", "")) if results else ""
            if not image_url:
                return fail("图片生成接口没有返回图片地址")
            download_started = time.perf_counter()
            downloaded = requests.get(image_url, timeout=90)
            downloaded.raise_for_status()
            raw = downloaded.content
            timings["imageDownloadMs"] = round(
                (time.perf_counter() - download_started) * 1000,
                1,
            )
        else:
            payload = {
                "model": model,
                "prompt": full_prompt,
                "size": f"{request_width}x{request_height}",
                "n": 1,
                "response_format": "b64_json",
            }
            request_started = time.perf_counter()
            response = requests.post(endpoint, headers=headers, json=payload, timeout=180)
            if response.status_code == 400:
                payload.pop("response_format", None)
                response = requests.post(endpoint, headers=headers, json=payload, timeout=180)
            timings["modelRequestMs"] = round(
                (time.perf_counter() - request_started) * 1000,
                1,
            )
            timings["modelResponseAt"] = _utc_now()
            response.raise_for_status()
            data = response.json().get("data", [])
            if not data:
                return fail("图片生成接口返回了空结果")
            first = data[0]
            if first.get("b64_json"):
                raw = base64.b64decode(first["b64_json"])
            elif first.get("url"):
                download_started = time.perf_counter()
                downloaded = requests.get(first["url"], timeout=90)
                downloaded.raise_for_status()
                raw = downloaded.content
                timings["imageDownloadMs"] = round(
                    (time.perf_counter() - download_started) * 1000,
                    1,
                )
            else:
                return fail("图片生成接口返回格式不受支持")
        diagnostics: dict[str, Any] = {}
        with Image.open(io.BytesIO(raw)) as opened:
            raw_image = opened.copy()
            cutout_started = time.perf_counter()
            prepared = _prepare_image(
                raw_image,
                slot,
                diagnostics=diagnostics,
            )
            timings["cutoutMs"] = round(
                (time.perf_counter() - cutout_started) * 1000,
                1,
            )
            timings["cutoutFinishedAt"] = _utc_now()
        slot["_lastTransparency"] = diagnostics
        if prepared is None:
            preserve_raw(digest)
            return fail(
                "图片背景或主体透明度处理失败："
                + str(diagnostics.get("reason", "未记录具体原因"))
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        prepared.save(target, optimize=True)
        validation_started = time.perf_counter()
        validation = _validate_decoration_asset(
            target,
            expected_subject,
            kind,
        )
        timings["validationMs"] = round(
            (time.perf_counter() - validation_started) * 1000,
            1,
        )
        timings["validationFinishedAt"] = _utc_now()
        if validation.get("hardFailure") and validation.get("hasText"):
            salvaged, removed_pixels, component_count = _keep_largest_alpha_component(
                prepared
            )
            if removed_pixels:
                slot["_lastSalvage"] = {
                    "strategy": "keep-largest-alpha-component",
                    "componentsBefore": component_count,
                    "removedPixels": removed_pixels,
                    "before": validation,
                }
                prepared = salvaged
                prepared.save(target, optimize=True)
                second_validation_started = time.perf_counter()
                validation = _validate_decoration_asset(
                    target,
                    expected_subject,
                    kind,
                )
                timings["secondValidationMs"] = round(
                    (time.perf_counter() - second_validation_started) * 1000,
                    1,
                )
        if not validation.get("allowed", True):
            preserve_raw(digest)
        if validation.get("hardFailure"):
            slot["_lastValidation"] = validation
            target.unlink(missing_ok=True)
            return fail(
                "生成素材包含文字："
                + str(validation.get("reason", ""))
            )
        finalize_timings()
        return {
            "id": f"generated-{digest}",
            "name": "生成装饰",
            "src": f"{public_prefix.rstrip('/')}/{target.name}",
            "width": prepared.width,
            "height": prepared.height,
            "sourceStrategy": "generated",
            "generationPrompt": full_prompt,
            "validation": validation,
        }
    except Exception as error:
        return fail(f"图片生成失败：{error}")
