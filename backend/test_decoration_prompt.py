"""装饰提示词文本模型的离线测试。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import decoration_prompt


def _response(payload: dict) -> mock.Mock:
    response = mock.Mock()
    response.status_code = 200
    response.ok = True
    response.json.return_value = {
        "choices": [{"message": {"content": json.dumps(payload, ensure_ascii=False)}}]
    }
    return response


class DecorationPromptTests(unittest.TestCase):
    STYLE = ["温暖", "克制", "自然", "手作感", "明快"]
    DECORATIONS = [
        {"id": "decoration_1", "function": "后方衬托", "kind": "涂鸦", "importance": "primary"},
    ]

    def test_text_model_returns_scene_and_item(self):
        payload = {
            "scene": "暖色纸感画面，商品居中，装饰作为背景衬托。",
            "decorations": [
                {"id": "decoration_1", "style": "手绘线条", "item": "简化陶瓷杯轮廓"},
            ],
        }
        env = {
            "AI_API_URL": "https://example.test/v1",
            "AI_API_KEY": "test-key",
            "AI_TEXT_MODEL": "text-model",
            "DECORATION_PLAN_REVIEW": "1",
        }
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("requests.post", return_value=_response(payload)) as post:
            with tempfile.TemporaryDirectory() as temporary:
                log_path = Path(temporary) / "decoration_plan.json"
                result = decoration_prompt.compose_decoration_prompts(
                    self.STYLE,
                    self.DECORATIONS,
                    "手工陶瓷杯",
                    log_path=log_path,
                    metadata={"jobId": "job-1"},
                    product_context={
                        "name": "手工陶瓷杯",
                        "shape": "vertical",
                        "mainColorRgb": [180, 160, 140],
                    },
                )
                logged = json.loads(log_path.read_text(encoding="utf-8"))
        self.assertEqual(result["source"], "text_model")
        self.assertIn("暖色纸感", result["scene"])
        self.assertEqual(result["decorations"][0]["item"], "简化陶瓷杯轮廓")
        self.assertEqual(post.call_count, 2)
        first_call, review_call = post.call_args_list
        self.assertEqual(first_call.kwargs["json"]["model"], "text-model")
        self.assertIn(
            "禁止猜测或还原参考海报",
            first_call.kwargs["json"]["messages"][0]["content"],
        )
        self.assertIn(
            "不要写材质、构图",
            first_call.kwargs["json"]["messages"][0]["content"],
        )
        self.assertIn(
            "必须是实际存在的实体物品",
            first_call.kwargs["json"]["messages"][0]["content"],
        )
        self.assertIn(
            "item 必须是实际存在的实体物品，不能是几何图形或特效",
            first_call.kwargs["json"]["messages"][0]["content"],
        )
        self.assertNotIn(
            "严禁写线条、细线、直线、折线、弧线、曲线、波浪线、声波",
            first_call.kwargs["json"]["messages"][0]["content"],
        )
        self.assertIn(
            "审核",
            review_call.kwargs["json"]["messages"][0]["content"],
        )
        self.assertNotIn(
            "不能是线条、细线、折线、弧线、波浪线或声波",
            logged["request"]["userPrompt"],
        )
        self.assertNotIn(
            "而不是线条、折线",
            review_call.kwargs["json"]["messages"][0]["content"],
        )
        self.assertEqual(logged["metadata"]["jobId"], "job-1")
        self.assertEqual(logged["result"]["decorations"][0]["id"], "decoration_1")
        self.assertIn("手工陶瓷杯", logged["request"]["userPrompt"])
        self.assertIn('"shape": "vertical"', logged["request"]["userPrompt"])

    def test_unreasonable_plan_is_replanned_once(self):
        first = {
            "scene": "第一版",
            "decorations": [
                {"id": "decoration_1", "style": "克制", "item": "圆形光斑"},
            ],
        }
        review = {
            "reasonable": False,
            "issues": ["物体可能重合超过一半"],
            "feedback": "把物体改为不重叠的轮廓元素",
        }
        second = {
            "scene": "第二版",
            "decorations": [
                {"id": "decoration_1", "style": "克制", "item": "右上方实心菱形"},
            ],
        }
        env = {
            "AI_API_URL": "https://example.test/v1",
            "AI_API_KEY": "test-key",
            "AI_TEXT_MODEL": "text-model",
            "DECORATION_PLAN_REVIEW": "1",
        }
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch(
                    "requests.post",
                    side_effect=[
                        _response(first),
                        _response(review),
                        _response(second),
                    ],
                ) as post:
            with tempfile.TemporaryDirectory() as temporary:
                log_path = Path(temporary) / "decoration_plan.json"
                result = decoration_prompt.compose_decoration_prompts(
                    self.STYLE,
                    self.DECORATIONS,
                    "手工陶瓷杯",
                    log_path=log_path,
                )
                logged = json.loads(log_path.read_text(encoding="utf-8"))
        self.assertEqual(post.call_count, 3)
        self.assertEqual(result["scene"], "第二版")
        self.assertEqual(result["decorations"][0]["item"], "右上方实心菱形")
        self.assertEqual(logged["planning"]["attemptCount"], 2)
        self.assertFalse(logged["review"]["reasonable"])

    def test_transparent_item_is_allowed_and_diversity_is_requested(self):
        plan = {
            "scene": "透明玻璃",
            "decorations": [
                {"id": "decoration_1", "style": "晶莹", "item": "透明水晶光环"},
            ],
        }
        review = {
            "reasonable": True,
            "issues": [],
            "feedback": "",
        }
        env = {
            "AI_API_URL": "https://example.test/v1",
            "AI_API_KEY": "test-key",
            "AI_TEXT_MODEL": "text-model",
        }
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch(
                    "requests.post",
                    side_effect=[_response(plan)],
                ) as post:
            with tempfile.TemporaryDirectory() as temporary:
                log_path = Path(temporary) / "decoration_plan.json"
                result = decoration_prompt.compose_decoration_prompts(
                    self.STYLE,
                    self.DECORATIONS,
                    "手工陶瓷杯",
                    log_path=log_path,
                )
                logged = json.loads(log_path.read_text(encoding="utf-8"))
        self.assertEqual(post.call_count, 1)
        self.assertEqual(result["decorations"][0]["item"], "透明水晶光环")
        self.assertEqual(logged["planning"]["attemptCount"], 1)
        self.assertFalse(logged["review"]["enabled"])
        system_prompt = post.call_args_list[0].kwargs["json"]["messages"][0]["content"]
        self.assertIn("题材应尽量多样", system_prompt)
        self.assertNotIn("禁止规划透明", system_prompt)

    def test_missing_decoration_falls_back(self):
        payload = {
            "scene": "整体画面",
            "decorations": [
                {"id": "dec_1", "style": "手绘", "item": "杯形轮廓"},
            ],
        }
        env = {"AI_API_URL": "https://example.test/v1", "AI_API_KEY": "k"}
        decorations = [
            {"id": "decoration_1", "function": "点缀", "kind": "涂鸦"},
            {"id": "decoration_2", "function": "后方衬托", "kind": "纹理"},
        ]
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("requests.post", return_value=_response(payload)):
            result = decoration_prompt.compose_decoration_prompts(
                self.STYLE, decorations, "陶杯"
            )
        self.assertEqual(result["source"], "local_fallback")
        self.assertEqual(len(result["decorations"]), 2)

    def test_unconfigured_uses_fallback(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with tempfile.TemporaryDirectory() as temporary:
                log_path = Path(temporary) / "decoration_plan.json"
                result = decoration_prompt.compose_decoration_prompts(
                    self.STYLE,
                    self.DECORATIONS,
                    "陶杯",
                    log_path=log_path,
                )
                logged = json.loads(log_path.read_text(encoding="utf-8"))
        self.assertEqual(result["source"], "local_fallback")
        self.assertIn("陶杯", result["decorations"][0]["item"])
        self.assertNotIn("涂鸦", result["decorations"][0]["item"])
        self.assertIn("not configured", logged["error"])

    def test_geometric_pattern_fallback_requests_an_abstract_geometry(self):
        decorations = [
            {
                "id": "geometry",
                "function": "版式几何装饰",
                "kind": "几何图案",
                "importance": "primary",
            }
        ]
        with mock.patch.dict(os.environ, {}, clear=True):
            result = decoration_prompt.compose_decoration_prompts(
                self.STYLE,
                decorations,
                "智能摄像头",
            )
        self.assertIn("封闭、有面积的", result["decorations"][0]["item"])
        self.assertNotIn("线条", result["decorations"][0]["item"])


if __name__ == "__main__":
    unittest.main()
