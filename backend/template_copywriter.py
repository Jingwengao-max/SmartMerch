"""Generate and refine copy for arbitrary dynamic template fields."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ai_copywriter import _data_url, _extract_json, configured as ai_configured


def _fields(template: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        field for field in template.get("fields", [])
        if field.get("type") != "image"
    ]


def _prompt(template: dict[str, Any], instruction: str = "") -> str:
    fields = _fields(template)
    field_lines = []
    for field in fields:
        max_chars = int(field.get("maxChars", 60))
        max_items = int(field.get("maxItems", 1))
        field_lines.append(
            f'- {field.get("key")}: {field.get("label", field.get("key"))}; '
            f'type={field.get("type", "text")}; maxChars={max_chars}; '
            f'maxItems={max_items}; 硬上限：最多 {max_chars} 个字符、最多 {max_items} 条'
        )
    return (
        "你是商品海报文案助手。模板只提供字段结构、长度和数量限制，"
        "不得继承参考海报的品牌、商品、物体、场景或任何原文字。"
        "用户提供的品牌、商品名和文字信息具有最高优先级；"
        "即使用户文字与商品图片看起来不同，也视为用户主动替换了商品，"
        "不得质疑、纠正或评论这种差异。"
        "只有用户未提供商品信息时，才根据商品图片识别商品。"
        "结合商品图片和字段要求生成三组文案。"
        "只返回 JSON 对象，不要 Markdown。结构必须为 "
        '{"copywriting":[{字段名:值}],"warning":"..."}。\n'
        "每个选项必须包含全部字段；列表字段返回字符串数组。"
        "不得虚构无法从图片确认的商品事实。\n"
        "硬性字数限制：任何字段都不得超过对应 maxChars；列表字段的每一条也分别"
        "不得超过 maxChars，条数不得超过 maxItems。宁可更短，不得超字后依赖程序截断。\n"
        "warning 只用于报告程序问题，不要描述图片与用户文字的差异。\n"
        "字段：\n" + "\n".join(field_lines) + instruction
    )


def _normalize(payload: dict[str, Any], template: dict[str, Any]) -> dict[str, Any]:
    options = payload.get("copywriting")
    if not isinstance(options, list):
        raise ValueError("AI 未返回 copywriting 数组。")
    cleaned = []
    for option in options[:3]:
        if not isinstance(option, dict):
            continue
        result: dict[str, Any] = {}
        for field in _fields(template):
            key = str(field["key"])
            value = option.get(key, "")
            max_chars = int(field.get("maxChars", 60))
            if field.get("type") == "list":
                values = value if isinstance(value, list) else [value]
                result[key] = [
                    str(item).strip()[:max_chars]
                    for item in values[: int(field.get("maxItems", 3))]
                    if str(item).strip()
                ]
            else:
                result[key] = str(value or "").strip()[:max_chars]
        if any(result.values()):
            cleaned.append(result)
    if not cleaned:
        raise ValueError("AI 没有生成可用文案。")
    return {
        "copywriting": cleaned,
        "warning": "",
    }


def _request(path: Path, template: dict[str, Any], user_text: str) -> dict[str, Any]:
    if not ai_configured():
        raise RuntimeError("尚未配置视觉模型。")
    import requests

    endpoint = os.environ["AI_API_URL"].strip().rstrip("/")
    if endpoint.endswith("/v1"):
        endpoint += "/chat/completions"
    elif not endpoint.endswith("/chat/completions"):
        endpoint += "/chat/completions"
    payload = {
        "model": os.getenv("AI_MODEL", "qwen3-vl-plus").strip(),
        "temperature": 0.6,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": _prompt(template)},
            {"role": "user", "content": [
                {"type": "text", "text": user_text},
                {"type": "image_url", "image_url": {"url": _data_url(path)}},
            ]},
        ],
    }
    headers = {
        "Authorization": f"Bearer {os.environ['AI_API_KEY'].strip()}",
        "Content-Type": "application/json",
    }
    response = requests.post(endpoint, headers=headers, json=payload, timeout=120)
    if response.status_code == 400:
        payload.pop("response_format", None)
        response = requests.post(endpoint, headers=headers, json=payload, timeout=120)
    if not response.ok:
        raise RuntimeError(
            f"视觉模型接口返回 HTTP {response.status_code}：{response.text[:600]}"
        )
    content = response.json()["choices"][0]["message"]["content"]
    if isinstance(content, list):
        content = "".join(
            str(item.get("text", "")) for item in content if isinstance(item, dict)
        )
    return _normalize(_extract_json(content), template)


def generate_template_copy(path: Path, template: dict[str, Any],
                           context: dict[str, Any]) -> dict[str, Any]:
    result = _request(
        path,
        template,
        "为模板生成三组文案。用户已有内容：\n"
        + json.dumps(context, ensure_ascii=False),
    )
    if any(str(field.get("key")) == "logo" for field in _fields(template)):
        fallback = str(
            context.get("logo")
            or context.get("brand")
            or context.get("title")
            or context.get("productName")
            or "BRAND"
        ).strip()[:24]
        for option in result.get("copywriting", []):
            if isinstance(option, dict) and not str(option.get("logo", "")).strip():
                option["logo"] = fallback
    return result


def refine_template_copy(path: Path, template: dict[str, Any],
                         current: dict[str, Any],
                         feedback: dict[str, Any]) -> dict[str, Any]:
    instructions = {
        key: value for key, value in feedback.items()
        if value not in ("", [], None)
    }
    return _request(
        path,
        template,
        "只修改以下字段，其余字段保持原值。\n当前文案：\n"
        + json.dumps(current, ensure_ascii=False)
        + "\n修改意见：\n"
        + json.dumps(instructions, ensure_ascii=False),
    )
