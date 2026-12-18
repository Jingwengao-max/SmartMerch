"""Generate one mandatory decoration for every template slot."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw

from decoration_catalog import append_decoration
from decoration_generator import generate_decoration_image


GenerationFunction = Callable[
    [dict[str, Any], str, list[str], Path, str],
    dict[str, Any] | None,
]
ProgressCallback = Callable[[dict[str, Any]], None]


def _draw_real_item_fallback(
    draw: ImageDraw.ImageDraw,
    width: int,
    height: int,
    subject: str,
    fill: str,
    accent: str,
    margin: int,
) -> None:
    """Draw a recognizable, stable placeholder for common real-object subjects."""
    center_x, center_y = width / 2, height / 2
    if "叶" in subject:
        points = []
        for index in range(24):
            ratio = index / 23
            points.append((
                margin + ratio * (width - margin * 2),
                center_y - math.sin(math.pi * ratio) * height * 0.32,
            ))
        for index in range(23, -1, -1):
            ratio = index / 23
            points.append((
                margin + ratio * (width - margin * 2),
                center_y + math.sin(math.pi * ratio) * height * 0.32,
            ))
        draw.polygon(points, fill=fill)
        draw.line(
            (margin, center_y, width - margin, center_y),
            fill=accent,
            width=max(2, round(min(width, height) * 0.018)),
        )
    elif "松果" in subject or "锥" in subject:
        for row in range(4):
            ratio = row / 4
            top = margin + ratio * (height - margin * 3)
            bottom = top + (height - margin * 2) / 3
            half_width = (width - margin * 2) * (0.32 + ratio * 0.28) / 2
            draw.ellipse(
                (
                    center_x - half_width,
                    top,
                    center_x + half_width,
                    bottom,
                ),
                fill=fill if row % 2 == 0 else accent,
            )
    elif "枝" in subject or "木" in subject:
        stroke = max(5, round(min(width, height) * 0.045))
        draw.line(
            (margin, height - margin, width - margin, margin),
            fill=fill,
            width=stroke,
        )
        draw.line(
            (center_x * 0.78, center_y * 1.12, width - margin, height * 0.34),
            fill=fill,
            width=max(3, round(stroke * 0.7)),
        )
        draw.line(
            (center_x, center_y, margin, height * 0.3),
            fill=fill,
            width=max(3, round(stroke * 0.7)),
        )
    elif any(token in subject for token in ("石", "岩", "矿石")):
        draw.polygon(
            [
                (width * 0.12, height * 0.62),
                (width * 0.23, height * 0.28),
                (width * 0.54, height * 0.13),
                (width * 0.88, height * 0.34),
                (width * 0.82, height * 0.78),
                (width * 0.39, height * 0.9),
            ],
            fill=fill,
        )
        draw.polygon(
            [
                (width * 0.23, height * 0.28),
                (width * 0.54, height * 0.13),
                (width * 0.62, height * 0.46),
                (width * 0.37, height * 0.55),
            ],
            fill=accent,
        )
    elif "花" in subject:
        for index in range(6):
            angle = index * math.pi / 3
            radius = min(width, height) * 0.2
            petal_x = center_x + math.cos(angle) * radius * 0.62
            petal_y = center_y + math.sin(angle) * radius * 0.62
            draw.ellipse(
                (
                    petal_x - radius * 0.48,
                    petal_y - radius * 0.48,
                    petal_x + radius * 0.48,
                    petal_y + radius * 0.48,
                ),
                fill=fill,
            )
        draw.ellipse(
            (
                center_x - radius * 0.42,
                center_y - radius * 0.42,
                center_x + radius * 0.42,
                center_y + radius * 0.42,
            ),
            fill=accent,
        )
    else:
        # A neutral solid token is preferable to inventing an unrelated symbol.
        draw.ellipse(
            (margin, margin, width - margin, height - margin),
            fill=fill,
        )


def _procedural_asset(slot: dict[str, Any], prompt: str,
                      palette: list[str], output_dir: Path,
                      public_prefix: str) -> dict[str, Any]:
    slot_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(slot.get("slotId", "decor")))
    digest = hashlib.sha256(
        f"{slot_id}|{prompt}|{json.dumps(palette, ensure_ascii=False)}".encode("utf-8")
    ).hexdigest()[:16]
    target = output_dir / f"procedural_{slot_id[:24]}_{digest}.png"
    width_ratio = max(0.2, min(5.0, float(slot.get("width", 1)) / max(
        1.0, float(slot.get("height", 1))
    )))
    long_edge = 640
    if width_ratio >= 1:
        width, height = long_edge, max(128, round(long_edge / width_ratio))
    else:
        width, height = max(128, round(long_edge * width_ratio)), long_edge
    if not target.is_file():
        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        fill = palette[1] if len(palette) > 1 else palette[0] if palette else "#c65d45"
        accent = palette[2] if len(palette) > 2 else fill
        margin = max(12, round(min(width, height) * 0.08))
        kind = str(slot.get("kind", "")).strip()
        if kind == "真实物品":
            _draw_real_item_fallback(
                draw,
                width,
                height,
                prompt,
                fill,
                accent,
                margin,
            )
        else:
            choice = int(digest[:4], 16) % 6
        if kind == "真实物品":
            pass
        elif choice == 0:
            draw.rounded_rectangle(
                (margin, height * 0.38, width - margin, height * 0.62),
                radius=margin,
                fill=fill,
            )
        elif choice == 1:
            points = []
            center_x, center_y = width / 2, height / 2
            outer = min(width, height) * 0.42
            inner = outer * 0.72
            for index in range(28):
                angle = -math.pi / 2 + index * math.pi / 14
                radius = outer if index % 2 == 0 else inner
                points.append((
                    center_x + math.cos(angle) * radius,
                    center_y + math.sin(angle) * radius,
                ))
            draw.polygon(points, fill=fill)
        elif choice == 2:
            draw.ellipse(
                (margin, margin, width - margin, height - margin),
                outline=fill,
                width=max(6, margin // 2),
            )
            draw.ellipse(
                (width * 0.38, height * 0.38, width * 0.62, height * 0.62),
                fill=accent,
            )
        elif choice == 3:
            for row in range(3):
                for column in range(4):
                    x = margin + column * (width - margin * 2) / 3
                    y = margin + row * (height - margin * 2) / 2
                    radius = max(4, min(width, height) * 0.035)
                    draw.ellipse(
                        (x - radius, y - radius, x + radius, y + radius),
                        fill=fill,
                    )
        elif choice == 4:
            draw.polygon(
                [
                    (width * 0.02, height * 0.62),
                    (width * 0.92, height * 0.36),
                    (width * 0.92, height * 0.48),
                    (width * 0.02, height * 0.76),
                ],
                fill=fill,
            )
        else:
            draw.line(
                (margin, height * 0.62, width - margin, height * 0.38),
                fill=fill,
                width=max(8, round(min(width, height) * 0.07)),
            )
            draw.ellipse(
                (
                    width * 0.48,
                    height * 0.36,
                    width * 0.62,
                    height * 0.52,
                ),
                fill=accent,
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        image.save(target, optimize=True)
    with Image.open(target) as image:
        asset_width, asset_height = image.size
    return {
        "id": f"procedural-{digest}",
        "name": "程序化装饰",
        "src": f"{public_prefix.rstrip('/')}/{target.name}",
        "width": asset_width,
        "height": asset_height,
        "sourceStrategy": "procedural",
    }


def _append_shape_fallback(document: dict[str, Any], slot: dict[str, Any],
                           palette: list[str], element_id: str,
                           reason: str) -> dict[str, Any]:
    fill = palette[1] if len(palette) > 1 else palette[0] if palette else "#c65d45"
    element = {
        "id": element_id,
        "type": "shape",
        "role": str(slot.get("role", "decoration")),
        "slotId": slot.get("slotId", element_id),
        "shape": "rect",
        "fill": fill,
        "opacity": max(0.08, min(0.55, float(slot.get("opacity", 0.3)) * 0.45)),
        "radius": max(8, round(min(
            float(slot.get("width", 1)),
            float(slot.get("height", 1)),
        ) * 0.16)),
        "x": round(float(slot.get("x", 0))),
        "y": round(float(slot.get("y", 0))),
        "width": max(1, round(float(slot.get("width", 1)))),
        "height": max(1, round(float(slot.get("height", 1)))),
        "rotation": float(slot.get("rotation", 0)),
        "zIndex": int(slot.get("zIndex", 2)),
        "sourceStrategy": "procedural",
        "selectionReason": reason,
    }
    document.setdefault("elements", []).append(element)
    return element


def _simple_render_subject(subject: str) -> str:
    """Reduce an over-specified plan to one static, renderable object."""
    text = re.split(r"[，,；;。]", subject.strip(), maxsplit=1)[0].strip()
    for phrase in (
        "无接触支撑状态",
        "无接触支撑",
        "磁悬浮",
        "悬浮的",
        "悬浮",
        "动态平衡感",
        "内部结构",
        "精密结构",
        "机关",
    ):
        text = text.replace(phrase, "")
    return re.sub(r"\s+", "", text) or subject.strip()


def _generate_slot_result(
    index: int,
    slot: dict[str, Any],
    *,
    poster_prompt: str,
    subject_prompt: str,
    palette: list[str],
    output_dir: Path,
    public_prefix: str,
    image_generator: GenerationFunction,
) -> dict[str, Any]:
    slot_id = str(slot["slotId"])
    base_subject = subject_prompt or str(
        slot.get("description") or "一个简洁的装饰主体"
    ).strip()
    simple_subject = _simple_render_subject(base_subject)
    kind = str(slot.get("kind", "")).strip()
    context = " ".join([
        poster_prompt,
        f"装饰位置：{slot.get('position', '')}",
        f"装饰主次：{slot.get('importance', 'secondary')}",
        f"槽位尺寸：{slot.get('width', 1)}×{slot.get('height', 1)}像素",
    ])
    attempt_prompts = [
        (
            base_subject,
            f"{base_subject}。{context}",
        ),
    ]
    if kind == "真实物品":
        attempt_prompts.append((
            simple_subject,
            f"{simple_subject}。主体是单个、完整、可辨识的真实实体物品。",
        ))
    else:
        attempt_prompts.append((
            simple_subject,
            f"{simple_subject}。只画指定主体。",
        ))
    record: dict[str, Any] = {
        "slotId": slot_id,
        "kind": kind,
        "subjectPrompt": subject_prompt,
        "attempts": [],
    }
    generated = None
    selected_attempt = None
    for attempt_index, (attempt_subject, attempt_prompt) in enumerate(
        attempt_prompts,
        start=1,
    ):
        # The image model receives only what it must draw and where/why it is
        # placed. Product identity, style, colors and other main-poster context
        # must never reach the decoration image model.
        generation_slot = {
            key: slot[key]
            for key in (
                "slotId",
                "role",
                "x",
                "y",
                "width",
                "height",
                "rotation",
                "zIndex",
                "opacity",
                "position",
                "function",
            )
            if key in slot
        }
        generation_slot.update({
            "kind": kind,
            "subjectPrompt": attempt_subject,
        })
        generation_slot.pop("_lastGenerationError", None)
        try:
            candidate = image_generator(
                generation_slot,
                attempt_prompt,
                palette,
                output_dir,
                public_prefix,
            )
        except Exception as error:
            candidate = None
            generation_slot["_lastGenerationError"] = str(error)
        validation = (
            candidate.get("validation")
            if isinstance(candidate, dict)
            else None
        )
        if validation is None:
            validation = generation_slot.get("_lastValidation")
        allowed = (
            validation.get("allowed", True)
            if isinstance(validation, dict)
            else True
        )
        record["attempts"].append({
            "attempt": attempt_index,
            "expectedSubject": attempt_subject,
            "prompt": attempt_prompt,
            "fullPrompt": (
                candidate.get("generationPrompt", "")
                if isinstance(candidate, dict)
                else ""
            ),
            "asset": candidate.get("src") if isinstance(candidate, dict) else "",
            "rawAsset": generation_slot.get("_lastRawPath", ""),
            "cutoutDiagnostics": generation_slot.get("_lastTransparency"),
            "timings": generation_slot.get("_lastTimings", {}),
            "salvage": generation_slot.get("_lastSalvage"),
            "validation": validation,
            "error": generation_slot.get("_lastGenerationError", ""),
        })
        if candidate and allowed:
            generated = candidate
            selected_attempt = attempt_index
            break

    return {
        "index": index,
        "slot": slot,
        "slotId": slot_id,
        "subjectPrompt": subject_prompt,
        "generated": generated,
        "selectedAttempt": selected_attempt,
        "record": record,
    }


def fill_required_decoration_slots(
    document: dict[str, Any],
    slots: list[dict[str, Any]],
    *,
    poster_prompt: str,
    slot_prompts: dict[str, str] | None = None,
    palette: list[str],
    output_dir: Path,
    public_prefix: str,
    image_generator: GenerationFunction = generate_decoration_image,
    generation_log: dict[str, Any] | None = None,
    on_progress: ProgressCallback | None = None,
) -> list[dict[str, Any]]:
    """Generate decoration assets concurrently; leave failed slots empty."""
    try:
        workers = max(1, min(5, int(os.getenv("DECORATION_GENERATION_WORKERS", "5"))))
    except ValueError:
        workers = 5
    worker_count = min(workers, max(1, len(slots)))
    results_by_id: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = {}
        for index, slot in enumerate(slots, start=1):
            slot_id = str(slot["slotId"])
            subject = (slot_prompts or {}).get(slot_id, "").strip()
            if on_progress:
                on_progress({
                    "slotId": slot_id,
                    "status": "running",
                    "message": f"正在生成装饰「{subject or slot.get('description', slot_id)}」",
                })
            future = executor.submit(
                _generate_slot_result,
                index,
                slot,
                poster_prompt=poster_prompt,
                subject_prompt=subject,
                palette=palette,
                output_dir=output_dir,
                public_prefix=public_prefix,
                image_generator=image_generator,
            )
            futures[future] = slot
        for future in as_completed(futures):
            result = future.result()
            slot_id = result["slotId"]
            results_by_id[slot_id] = result
            if generation_log is not None:
                generation_log[slot_id] = result["record"]
            if on_progress:
                if result["generated"]:
                    message = f"已生成装饰「{result['subjectPrompt'] or slot_id}」"
                else:
                    message = f"未生成装饰「{result['subjectPrompt'] or slot_id}」，已留空"
                on_progress({
                    "slotId": slot_id,
                    "status": "done",
                    "message": message,
                })

    resolved: list[dict[str, Any]] = []
    for slot in slots:
        result = results_by_id[str(slot["slotId"])]
        slot_id = result["slotId"]
        index = result["index"]
        record = result["record"]
        generated = result["generated"]
        if generated:
            element = append_decoration(
                document,
                slot,
                generated,
                f"decoration-{slot_id}-{index}",
                "generated",
            )
            element["selectionReason"] = (
                f"第 {result['selectedAttempt']} 次生成通过主体语义校验"
            )
            record["selected"] = {
                "source": generated.get("src", ""),
                "sourceStrategy": "generated",
                "reason": element["selectionReason"],
            }
        else:
            record["selected"] = {
                "source": "",
                "sourceStrategy": "skipped",
                "reason": "生成或验收失败，装饰槽位留空",
            }
            continue
        resolved.append(element)
    return resolved
