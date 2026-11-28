"""Optional image-generation fallback for decoration slots missing in the library."""

from __future__ import annotations

import base64
import hashlib
import io
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np
from PIL import Image

from ai_copywriter import _data_url, _extract_json, configured as ai_configured


DECORATION_PROMPT_GUARD = (
    "素材应位于图片正中央，边界分明，用易于抠图的纯色背景。不允许有文字。"
)
DECORATION_BACKGROUND_COLOR = (0, 255, 0)
DECORATION_BACKGROUND_HEX = "#00FF00"
_BACKGROUND_HARD_DISTANCE = 26.0
_BACKGROUND_SOFT_DISTANCE = 62.0
_REMBG_SESSION = None
_REMBG_MODEL = ""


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


def _background_key_color(palette: list[str]) -> tuple[int, int, int]:
    """Return the one chroma-key color used by every generated decoration."""
    del palette
    return DECORATION_BACKGROUND_COLOR


def _rgb_distance(rgb: np.ndarray, color: tuple[int, int, int]) -> np.ndarray:
    delta = rgb[..., :3].astype(np.int16) - np.asarray(color, dtype=np.int16)
    return np.sqrt(np.sum(delta.astype(np.float32) ** 2, axis=-1))


def _detect_flat_background_color(
    image: Image.Image,
    expected_color: tuple[int, int, int] | None = None,
) -> tuple[int, int, int] | None:
    """Detect a flat backdrop without confusing transparent margins for it."""
    rgba = image.convert("RGBA")
    pixels = np.asarray(rgba, dtype=np.uint8)
    bounds = rgba.getchannel("A").getbbox()
    if not bounds:
        return None
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    band = max(3, round(min(width, height) * 0.04))
    sides = (
        pixels[top:min(bottom, top + band), left:right],
        pixels[max(top, bottom - band):bottom, left:right],
        pixels[top:bottom, left:min(right, left + band)],
        pixels[top:bottom, max(left, right - band):right],
    )
    visible_sides = [side[side[..., 3] > 16] for side in sides]
    visible = [side for side in visible_sides if side.size]
    if not visible:
        return None
    samples = np.concatenate(visible, axis=0)
    total_band_pixels = sum(side.shape[0] * side.shape[1] for side in sides)
    visible_fraction = samples.shape[0] / max(1, total_band_pixels)

    if expected_color is not None:
        border_support = np.mean(
            _rgb_distance(samples, expected_color) <= _BACKGROUND_SOFT_DISTANCE
        )
        all_visible = pixels[pixels[..., 3] > 16]
        total_support = float(np.mean(
            _rgb_distance(all_visible, expected_color) <= _BACKGROUND_SOFT_DISTANCE
        )) if all_visible.size else 0.0
        if total_support >= 0.08 and (
            border_support >= 0.08 or total_support >= 0.3
        ):
            return expected_color

    if visible_fraction < 0.42:
        return None

    quantized = samples[:, :3] // 8
    colors, counts = np.unique(quantized, axis=0, return_counts=True)
    dominant_index = int(np.argmax(counts))
    dominant_bin = colors[dominant_index]
    in_bin = np.all(quantized == dominant_bin, axis=1)
    key_color = tuple(
        int(round(value))
        for value in np.median(samples[in_bin, :3], axis=0)
    )
    total_support = float(
        np.mean(_rgb_distance(samples, key_color) <= _BACKGROUND_SOFT_DISTANCE)
    )
    if total_support < 0.55:
        return None

    side_supports = []
    for side in visible_sides:
        if not side.size:
            side_supports.append(0.0)
            continue
        side_supports.append(float(np.mean(
            _rgb_distance(side, key_color) <= _BACKGROUND_SOFT_DISTANCE
        )))
    if sum(value >= 0.55 for value in side_supports) < 3:
        return None

    subject = pixels[top:bottom, left:right]
    subject_visible = subject[subject[..., 3] > 16]
    if subject_visible.size:
        visible_share = float(np.mean(
            _rgb_distance(subject_visible, key_color) <= _BACKGROUND_SOFT_DISTANCE
        ))
        # A near-uniform object can look like a rectangular background after
        # cropping. Only remove a flat backdrop when another visible subject
        # occupies a meaningful part of its bounding box.
        if visible_share > 0.97:
            return None
    return key_color


def _remove_flat_background(
    image: Image.Image,
    expected_color: tuple[int, int, int] | None = None,
) -> tuple[Image.Image, tuple[int, int, int] | None]:
    """Remove a generated flat backdrop, including color enclosed by holes."""
    rgba = image.convert("RGBA")
    key_color = _detect_flat_background_color(rgba, expected_color)
    if key_color is None and expected_color is not None:
        key_color = _detect_flat_background_color(rgba)
    if key_color is None:
        return rgba, None

    pixels = np.asarray(rgba, dtype=np.uint8).copy()
    distance = _rgb_distance(pixels, key_color)
    original_alpha = pixels[..., 3].astype(np.float32)
    feather = np.clip(
        (distance - _BACKGROUND_HARD_DISTANCE)
        / (_BACKGROUND_SOFT_DISTANCE - _BACKGROUND_HARD_DISTANCE),
        0.0,
        1.0,
    )
    pixels[..., 3] = np.clip(
        np.rint(original_alpha * feather),
        0,
        255,
    ).astype(np.uint8)
    remaining = int(np.count_nonzero(pixels[..., 3] > 16))
    original = int(np.count_nonzero(original_alpha > 16))
    if remaining < max(16, round(original * 0.002)):
        return rgba, None
    return Image.fromarray(pixels, "RGBA"), key_color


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


def _remove_background_with_model(image: Image.Image) -> Image.Image:
    global _REMBG_MODEL, _REMBG_SESSION
    from rembg import new_session, remove

    model = os.getenv(
        "DECORATION_REMBG_MODEL",
        "isnet-general-use",
    ).strip() or "isnet-general-use"
    if _REMBG_SESSION is None or _REMBG_MODEL != model:
        try:
            _REMBG_SESSION = new_session(model)
        except Exception:
            if model == "u2net":
                raise
            _REMBG_SESSION = new_session("u2net")
            model = "u2net"
        _REMBG_MODEL = model
    return remove(image.convert("RGB"), session=_REMBG_SESSION).convert("RGBA")


def _transparent_cutout(
    image: Image.Image,
    expected_background: tuple[int, int, int] | None = None,
) -> Image.Image:
    rgba = image.convert("RGBA")
    cleaned, key_color = _remove_flat_background(rgba, expected_background)
    if key_color is not None:
        return cleaned

    alpha = rgba.getchannel("A")
    if alpha.getextrema()[0] < 250 and _alpha_bbox_coverage(rgba) <= 0.94:
        return rgba
    return _remove_background_with_model(rgba)


def _prepare_image(
    payload: Image.Image,
    slot: dict[str, Any],
    expected_background: tuple[int, int, int] | None = None,
) -> Image.Image | None:
    cutout = _transparent_cutout(payload, expected_background)
    bbox = cutout.getchannel("A").getbbox()
    if not bbox:
        return None
    if _visible_ratio(cutout) > 0.9:
        return None
    pad = max(6, round(min(cutout.size) * 0.015))
    cutout = cutout.crop((
        max(0, bbox[0] - pad),
        max(0, bbox[1] - pad),
        min(cutout.width, bbox[2] + pad),
        min(cutout.height, bbox[3] + pad),
    ))
    request_width, request_height = _request_size(slot)
    target_edge = max(request_width, request_height)
    cutout.thumbnail((target_edge, target_edge), Image.Resampling.LANCZOS)
    if max(cutout.width, cutout.height) < 96:
        return None
    ratio = _visible_ratio(cutout)
    if (
        ratio < 0.02
        or (
            not _has_transparent_corners(cutout)
            and _transparent_border_fraction(cutout) > 0.35
        )
    ):
        return None
    return cutout


def _generation_prompt(
    prompt: str,
    palette: list[str],
    aspect: float,
    background_color: tuple[int, int, int],
    kind: str = "",
) -> str:
    colors = "、".join(palette[:4]) or "与海报主体协调的配色"
    background_hex = "#" + "".join(f"{value:02X}" for value in background_color)
    kind = str(kind or "").strip()
    if kind == "真实物品":
        subject_rule = (
            "这是硬性要求：主体必须是单个、完整、可辨识的真实实体物品，"
            "采用实物摄影或产品静物摄影质感，准确画出下面指定的物体本身。"
            "禁止铁艺框架、金属镂空框、装饰边框、抽象线条、线稿、图标、"
            "吊坠造型或其他替代物。"
        )
    elif kind == "几何图形":
        subject_rule = (
            "主体必须是下面指定的单个简洁几何图形本身，"
            "不要扩写成复杂的铁艺雕花、外框或无关装饰。"
        )
    else:
        subject_rule = "主体必须准确对应下面的唯一指定对象。"
    return (
        f"画面唯一主体：{prompt[:360]}。"
        + subject_rule
        + "主体完整，背景必须是单一纯色。"
        "不要文字、Logo、水印、拼图或人物，不要多个主体。"
        + DECORATION_PROMPT_GUARD
        + f"这是硬性要求：背景只能是统一的亮绿色 {background_hex}，"
        "整张画布除主体以外的每个像素都必须接近该色号。"
        "不得改成白色、灰色、浅绿色或其他绿色，不得出现透明底、渐变、纹理、"
        "地面、投影或倒影。"
        "细线必须连续，镂空和网眼内部必须露出同一背景色。"
        + f"画面主题：{prompt[:600]}。"
        + f"参考配色：{colors}。目标宽高比约 {aspect:.2f}，主体居中，"
        "占画面面积约 30% 到 70%，并保留少量安全边距。"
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
                    '"is_real_object":true/false,"is_decorative_frame":true/false,'
                    '"observed_subject":"画面实际主体","reason":"简短原因"}。'
                    "任何字母、数字、汉字、Logo、水印都算 has_text=true。"
                    "matches_request 只有在画面清楚呈现期望主体的种类和形状时才为 true；"
                    "仅仅是漂亮装饰、抽象线条、铁艺框或相似但不相同的物体时必须为 false。"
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
        is_real_object = _json_bool(result.get("is_real_object"), True)
        is_decorative_frame = _json_bool(
            result.get("is_decorative_frame"),
            False,
        )
        hard_failure = has_text or full_poster
        semantic_match = matches_request and single_subject
        if kind == "真实物品":
            semantic_match = (
                semantic_match
                and is_real_object
                and not is_decorative_frame
            )
        return {
            "checked": True,
            "allowed": not hard_failure and semantic_match,
            "hardFailure": hard_failure,
            "hasText": has_text,
            "singleSubject": single_subject,
            "fullPoster": full_poster,
            "matchesRequest": matches_request,
            "isRealObject": is_real_object,
            "isDecorativeFrame": is_decorative_frame,
            "observedSubject": str(result.get("observed_subject", ""))[:300],
            "reason": str(result.get("reason", ""))[:500],
        }
    except Exception as error:
        # A temporarily unavailable QA endpoint should not silently replace a
        # generated asset with an unrelated procedural shape.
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

    def fail(reason: str) -> None:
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
    background_color = _background_key_color(palette)
    full_prompt = _generation_prompt(
        prompt,
        palette,
        aspect,
        background_color,
        kind,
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
                validation = _validate_decoration_asset(
                    target,
                    expected_subject,
                    kind,
                )
                if validation.get("hardFailure"):
                    slot["_lastValidation"] = validation
                    target.unlink(missing_ok=True)
                    return fail(
                        "生成素材包含文字、多个主体或完整海报："
                        + str(validation.get("reason", ""))
                    )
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
                        "文字,字母,数字,汉字,Logo,水印,边框,拼图,人物,"
                        "多个主体,复杂背景,海报版式,白色背景,灰色背景,"
                        "浅绿色背景,渐变背景,地面,投影,倒影"
                        + (
                            ",铁艺框架,金属镂空框,铁丝网,抽象线条,线稿,"
                            "图标,吊坠,装饰外框"
                            if kind == "真实物品"
                            else ""
                        )
                    ),
                },
            }
            response = requests.post(endpoint, headers=headers, json=payload, timeout=180)
            if response.status_code == 400:
                payload["parameters"].pop("negative_prompt", None)
                response = requests.post(endpoint, headers=headers, json=payload, timeout=180)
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
            downloaded = requests.get(image_url, timeout=90)
            downloaded.raise_for_status()
            raw = downloaded.content
        else:
            payload = {
                "model": model,
                "prompt": full_prompt,
                "size": f"{request_width}x{request_height}",
                "n": 1,
                "response_format": "b64_json",
            }
            response = requests.post(endpoint, headers=headers, json=payload, timeout=180)
            if response.status_code == 400:
                payload.pop("response_format", None)
                response = requests.post(endpoint, headers=headers, json=payload, timeout=180)
            response.raise_for_status()
            data = response.json().get("data", [])
            if not data:
                return fail("图片生成接口返回了空结果")
            first = data[0]
            if first.get("b64_json"):
                raw = base64.b64decode(first["b64_json"])
            elif first.get("url"):
                downloaded = requests.get(first["url"], timeout=90)
                downloaded.raise_for_status()
                raw = downloaded.content
            else:
                return fail("图片生成接口返回格式不受支持")
        with Image.open(io.BytesIO(raw)) as opened:
            raw_image = opened.copy()
            prepared = _prepare_image(
                raw_image,
                slot,
                expected_background=background_color,
            )
        if prepared is None:
            preserve_raw(digest)
            return fail("图片背景或主体透明度处理失败")
        output_dir.mkdir(parents=True, exist_ok=True)
        prepared.save(target, optimize=True)
        validation = _validate_decoration_asset(
            target,
            expected_subject,
            kind,
        )
        if not validation.get("allowed", True):
            preserve_raw(digest)
        if validation.get("hardFailure"):
            slot["_lastValidation"] = validation
            target.unlink(missing_ok=True)
            return fail(
                "生成素材包含文字、多个主体或完整海报："
                + str(validation.get("reason", ""))
            )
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
