"""Use a text-only model to turn decoration intents into concrete image prompts."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _url() -> str:
    return (os.getenv("AI_TEXT_API_URL") or os.getenv("AI_API_URL") or "").strip()


def _key() -> str:
    return (os.getenv("AI_TEXT_API_KEY") or os.getenv("AI_API_KEY") or "").strip()


def _model() -> str:
    return (
        os.getenv("AI_TEXT_MODEL")
        or os.getenv("AI_MODEL")
        or "qwen-plus"
    ).strip()


def configured() -> bool:
    return bool(_url() and _key())


def _endpoint() -> str:
    url = _url().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1"):
        return f"{url}/chat/completions"
    return f"{url}/chat/completions"


SYSTEM_PROMPT = """你是电商海报装饰规划器。你会收到商品信息、至多五个抽象风格形容词，以及若干装饰槽位的功能、类型、重要度和相对位置。

请先简要描述海报氛围，再为每个装饰指定一个具体、单一、可独立绘制的物体或图形。

硬性要求：
1. style 只写抽象视觉风格形容词；不要写材质、构图、光照方案或具体物体。
2. item 必须与当前商品和整体氛围相关，只写一个具体物体或图形本身。
   不写位置、姿态、运动状态、悬浮、内部结构、连接方式或画面构图。
3. 不要出现文字、Logo、水印、边框、拼图、人物，也不要多个主体。
4. 每个 decoration 的 id 必须原样返回，不能新增、遗漏或改写。
5. scene 只描述氛围和视觉重点，2 到 3 句话，不描述构图、材质或具体物体。
6. 位置提示只用于确定槽位，不得把位置信息重复写进 item。
7. 禁止猜测或还原参考海报中的品牌、商品、物体、文案和具体装饰。
   装饰题材只能根据当前商品信息和风格重新设计。

只返回 JSON，不要 Markdown：
{"scene":"整体氛围描述","decorations":[{"id":"decoration_1","style":"抽象视觉风格","item":"具体物体或图形"}]}"""


def _fallback(style: list[str], decorations: list[dict[str, Any]],
              product_title: str = "") -> dict[str, Any]:
    style_text = "、".join(style[:5]) or "简洁、克制"
    product_text = product_title.strip() or "当前商品"
    return {
        "scene": f"整体画面以{style_text}为基调，围绕商品组织视觉重心，装饰保持单一主体。",
        "decorations": [
            {
                "id": str(item.get("id", "")),
                "style": style_text,
                "item": (
                    f"与{product_text}主题相关的单一装饰物，"
                    f"功能为{item.get('function') or '装饰'}"
                ),
            }
            for item in decorations
        ],
        "source": "local_fallback",
    }


def _normalize(raw: dict[str, Any], expected: list[str]) -> dict[str, Any]:
    scene = str(raw.get("scene", "")).strip()[:600]
    items = raw.get("decorations")
    if not isinstance(items, list):
        items = []
    by_id = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id", "")).strip()
        if item_id in expected:
            by_id[item_id] = {
                "id": item_id,
                "style": str(item.get("style", "")).strip()[:160],
                "item": str(item.get("item", "")).strip()[:300],
            }
    result = []
    for item_id in expected:
        entry = by_id.get(item_id)
        if not entry or not entry["item"]:
            return {}
        result.append(entry)
    return {"scene": scene, "decorations": result, "source": "text_model"}


def compose_decoration_prompts(
    style: list[str],
    decorations: list[dict[str, Any]],
    product_title: str,
    log_path: Path | None = None,
    metadata: dict[str, Any] | None = None,
    product_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Style/decorations + product title -> overall scene and per-slot prompts."""
    expected = [str(item.get("id", "")) for item in decorations if item.get("id")]
    if not expected:
        return {"scene": "", "decorations": [], "source": "empty"}

    lines = [
        f"- id={item.get('id')}，功能={item.get('function', '装饰')}，"
        f"类型={item.get('kind', '图形')}，重要度={item.get('importance', 'secondary')}，"
        f"位置提示={item.get('description') or '未提供'}"
        for item in decorations
    ]
    user_text = (
        f"风格形容词：{'、'.join(style[:5]) or '未提供'}\n"
        f"商品标题：{product_title or '未提供'}\n"
        f"商品信息：{json.dumps(product_context or {}, ensure_ascii=False)}\n"
        "装饰列表：\n" + "\n".join(lines)
    )

    def finish(result: dict[str, Any], raw_response: Any = None,
               error: str = "") -> dict[str, Any]:
        if log_path:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(
                json.dumps({
                    "createdAt": datetime.now(timezone.utc).isoformat(),
                    "metadata": metadata or {},
                    "input": {
                        "style": style[:5],
                        "productTitle": product_title,
                        "productContext": product_context or {},
                        "decorations": decorations,
                    },
                    "request": {
                        "model": _model(),
                        "systemPrompt": SYSTEM_PROMPT,
                        "userPrompt": user_text,
                    },
                    "rawResponse": raw_response,
                    "error": error,
                    "result": result,
                }, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return result

    if not configured():
        return finish(
            _fallback(style, decorations, product_title),
            error="text model is not configured",
        )

    import requests

    payload = {
        "model": _model(),
        "temperature": 0.5,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_text},
        ],
    }
    headers = {"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"}
    try:
        response = requests.post(_endpoint(), headers=headers, json=payload, timeout=60)
        if response.status_code == 400:
            payload.pop("response_format", None)
            response = requests.post(_endpoint(), headers=headers, json=payload, timeout=60)
    except Exception as error:
        return finish(
            _fallback(style, decorations, product_title),
            error=str(error)[:500],
        )
    if not response.ok:
        return finish(
            _fallback(style, decorations, product_title),
            raw_response=response.text[:5000],
            error=f"HTTP {response.status_code}",
        )
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except Exception as error:
        return finish(
            _fallback(style, decorations, product_title),
            raw_response=response.text[:5000],
            error=f"invalid response body: {error}",
        )
    if isinstance(content, list):
        content = "".join(
            str(item.get("text", "")) for item in content if isinstance(item, dict)
        )
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end < start:
        return finish(
            _fallback(style, decorations, product_title),
            raw_response=content[:5000],
            error="model did not return JSON",
        )
    try:
        parsed = json.loads(content[start:end + 1])
    except json.JSONDecodeError as error:
        return finish(
            _fallback(style, decorations, product_title),
            raw_response=content[:5000],
            error=f"invalid JSON: {error}",
        )
    normalized = _normalize(parsed, expected)
    if not normalized:
        return finish(
            _fallback(style, decorations, product_title),
            raw_response=content[:5000],
            error="model response missing required decoration ids",
        )
    return finish(normalized, raw_response=parsed)
