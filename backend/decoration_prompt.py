"""Use a text-only model to turn decoration intents into concrete image prompts."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def review_enabled() -> bool:
    value = os.getenv("DECORATION_PLAN_REVIEW", "0").strip().lower()
    return value in {"1", "true", "yes", "on"}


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
2. item 必须与当前商品和整体氛围相关，只写一个具体、单一、可独立绘制的对象本身。
   不写位置、姿态、运动状态、悬浮、内部结构、连接方式或画面构图。
3. 当槽位类型为“装饰”时，item 必须是实际存在的实体物品，例如花瓶、书本、
   蜡烛、茶杯、花果、摆件或小型生活用品；不能是声波、光效、轨迹、抽象线条、
   几何图形、气团或其他无法独立存在的特效。
4. 当槽位类型为“几何图案”时，item 必须是封闭、有面积、可独立绘制的几何图形，
   例如圆形、圆环、圆角方块、三角形、六边形或菱形；
   严禁写线条、细线、直线、折线、弧线、曲线、波浪线、声波、网格、网眼或线稿。
5. 不要出现文字、Logo、水印、边框、拼图、人物，也不要多个主体。
6. 每个 decoration 的 id 必须原样返回，不能新增、遗漏或改写。
7. scene 只描述氛围和视觉重点，2 到 3 句话，不描述构图、材质或具体物体。
8. 位置提示只用于确定槽位，不得把位置信息重复写进 item。
9. 禁止猜测或还原参考海报中的品牌、商品、物体、文案和具体装饰。
   装饰题材只能根据当前商品信息和风格重新设计。
10. 任意两个规划物体在成品中的可见主体，重合面积不得超过较小物体的 50%。
   如果两个槽位框本身重叠超过一半，必须让其中一个成为背景化、轮廓化或负空间
   元素，并保证两者实际可见主体仍然不重叠过半。
11. 各装饰题材应尽量多样，避免多个槽位反复使用同类物体或相似造型。
    选择时要结合商品语义、槽位空间大小、信息主次和相邻元素搭配关系。

只返回 JSON，不要 Markdown：
{"scene":"整体氛围描述","decorations":[{"id":"decoration_1","style":"抽象视觉风格","item":"具体物体或图形"}]}"""


REVIEW_PROMPT = """你是海报装饰规划审核员。对照原始要求检查规划是否合理，只返回 JSON。

重点检查：
1. 所有 id 是否完整且一一对应。
2. item 是否与商品、风格、槽位功能和重要度合理相关。
3. 是否会出现文字、Logo、人物、边框、多个主体或具体参考图复刻。
4. 任意两个规划物体的可见主体是否可能重合超过较小物体的 50%。
5. 槽位框重叠时，规划是否利用背景化、轮廓化或负空间避免主体冲突。
6. 多个槽位是否题材过于重复，是否契合商品语义、槽位空间和相邻元素搭配。
7. 类型为“装饰”的 item 是否是可独立摆放的实际物品，而不是声波、光效或抽象图形。
8. 类型为“几何图案”的 item 是否是封闭、有面积的几何图形，而不是线条、折线、
   弧线、波浪线或声波。

只返回：
{"reasonable":true/false,"issues":["问题"],"feedback":"给规划器的简短修改指令"}"""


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
                    "封闭、有面积的圆角方形几何图形"
                    if str(item.get("kind", "")).strip() == "几何图案"
                    else
                    f"与{product_text}主题相关的单一实际装饰物品，"
                    f"功能为{item.get('function') or '装饰'}，可独立摆放"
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
            item_text = str(item.get("item", "")).strip()
            by_id[item_id] = {
                "id": item_id,
                "style": str(item.get("style", "")).strip()[:160],
                "item": item_text[:300],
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
    """Plan decorations, review the result, and replan at most once."""
    expected = [str(item.get("id", "")) for item in decorations if item.get("id")]
    if not expected:
        return {"scene": "", "decorations": [], "source": "empty"}

    lines = [
        f"- id={item.get('id')}，功能={item.get('function', '装饰')}，"
        f"类型={item.get('kind', '图形')}，重要度={item.get('importance', 'secondary')}，"
        f"位置提示={item.get('description') or '未提供'}，"
        f"槽位框={json.dumps(item.get('bbox'), ensure_ascii=False)}"
        for item in decorations
    ]
    user_text = (
        f"风格形容词：{'、'.join(style[:5]) or '未提供'}\n"
        f"商品标题：{product_title or '未提供'}\n"
        f"商品信息：{json.dumps(product_context or {}, ensure_ascii=False)}\n"
        "装饰列表：\n" + "\n".join(lines)
        + "\n硬约束：任意两个规划物体的可见主体重合面积不得超过较小物体的 50%；"
        "槽位框重叠超过一半时，必须通过背景化、轮廓化或负空间处理避免主体碰撞。"
        "类型为“装饰”的 item 必须是实际物品；类型为“几何图案”的 item 必须是"
        "封闭、有面积的几何图形，不能是线条、细线、折线、弧线、波浪线或声波。"
        "不同槽位应尽量题材多样，并综合考虑商品语义、空间大小、主次和搭配关系。"
    )
    planning_attempts: list[dict[str, Any]] = []

    def finish(
        result: dict[str, Any],
        raw_response: Any = None,
        error: str = "",
        review: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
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
                    "planning": {
                        "attemptCount": len(planning_attempts),
                        "maxAttempts": 2,
                        "attempts": planning_attempts,
                    },
                    "review": review or {},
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

    headers = {"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"}

    def call_json(system_prompt: str, prompt: str, temperature: float) -> tuple[
        dict[str, Any] | None,
        str,
        str,
    ]:
        payload = {
            "model": _model(),
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            response = requests.post(
                _endpoint(),
                headers=headers,
                json=payload,
                timeout=60,
            )
            if response.status_code == 400:
                payload.pop("response_format", None)
                response = requests.post(
                    _endpoint(),
                    headers=headers,
                    json=payload,
                    timeout=60,
                )
        except Exception as error:
            return None, "", str(error)[:500]
        if not response.ok:
            return None, response.text[:5000], f"HTTP {response.status_code}"
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except Exception as error:
            return None, response.text[:5000], f"invalid response body: {error}"
        if isinstance(content, list):
            content = "".join(
                str(item.get("text", ""))
                for item in content
                if isinstance(item, dict)
            )
        start, end = content.find("{"), content.rfind("}")
        if start < 0 or end < start:
            return None, content[:5000], "model did not return JSON"
        try:
            parsed = json.loads(content[start:end + 1])
        except json.JSONDecodeError as error:
            return None, content[:5000], f"invalid JSON: {error}"
        if not isinstance(parsed, dict):
            return None, content[:5000], "model JSON must be an object"
        return parsed, content[:5000], ""

    def plan_once(
        attempt: int,
        feedback: str = "",
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str, str]:
        prompt = user_text
        if feedback:
            prompt += f"\n上一版审核意见：{feedback}\n请据此重新规划。"
        started_at = _utc_now()
        started = time.perf_counter()
        parsed, raw_content, error = call_json(
            SYSTEM_PROMPT,
            prompt,
            0.5,
        )
        normalized = _normalize(parsed or {}, expected)
        planning_attempts.append({
            "attempt": attempt,
            "startedAt": started_at,
            "finishedAt": _utc_now(),
            "durationMs": round((time.perf_counter() - started) * 1000, 1),
            "prompt": prompt,
            "rawResponse": parsed if parsed is not None else raw_content,
            "result": normalized,
            "error": error or (
                "" if normalized else "missing or incomplete decoration ids"
            ),
        })
        return normalized or None, parsed, raw_content, error

    first_plan, first_raw, _, first_error = plan_once(1)
    if not first_plan:
        second_plan, _, second_raw, second_error = plan_once(
            2,
            "上一版规划不完整或未满足要求。请保证 id 完整，并让题材更贴合商品、"
            "更有多样性，同时考虑槽位空间、信息主次和相邻元素搭配。",
        )
        if second_plan:
            return finish(
                second_plan,
                raw_response=second_raw,
            )
        return finish(
            _fallback(style, decorations, product_title),
            raw_response=first_raw,
            error=second_error or first_error or "both planning attempts failed",
        )

    if not review_enabled():
        return finish(
            first_plan,
            raw_response=first_raw,
            review={"enabled": False},
        )

    review_prompt = (
        f"原始要求：\n{user_text}\n\n"
        f"待审核规划：\n{json.dumps(first_plan, ensure_ascii=False, indent=2)}"
    )
    review_started_at = _utc_now()
    review_started = time.perf_counter()
    review_raw, review_content, review_error = call_json(
        REVIEW_PROMPT,
        review_prompt,
        0.0,
    )
    reasonable = bool(review_raw and review_raw.get("reasonable", True))
    issues = review_raw.get("issues", []) if isinstance(review_raw, dict) else []
    feedback = str(review_raw.get("feedback", "")).strip() if isinstance(
        review_raw, dict
    ) else ""
    review_record = {
        "enabled": True,
        "startedAt": review_started_at,
        "finishedAt": _utc_now(),
        "durationMs": round((time.perf_counter() - review_started) * 1000, 1),
        "rawResponse": review_raw if review_raw is not None else review_content,
        "reasonable": reasonable if review_raw is not None else True,
        "issues": issues if isinstance(issues, list) else [],
        "feedback": feedback,
        "error": review_error,
    }

    if reasonable or review_raw is None:
        return finish(
            first_plan,
            raw_response=first_raw,
            review=review_record,
        )

    second_plan, second_raw, _, second_error = plan_once(
        2,
        feedback or "；".join(str(item) for item in issues),
    )
    if second_plan:
        return finish(
            second_plan,
            raw_response=second_raw,
            review=review_record,
        )
    return finish(
        first_plan,
        raw_response=first_raw,
        error=second_error or "second planning attempt failed",
        review=review_record,
    )
