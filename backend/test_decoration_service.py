import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from decoration_generator import (
    DECORATION_NO_TEXT_GUARD,
    DECORATION_PROMPT_GUARD,
    _generation_prompt,
    _get_rembg_session,
    _has_transparent_corners,
    _keep_largest_alpha_component,
    _prepare_image,
    _remove_background_with_model,
    _remove_detached_alpha_artifacts,
    _request_size,
    _soften_alpha_edges,
    _validate_decoration_asset,
)
from decoration_service import fill_required_decoration_slots


class DecorationServiceTests(unittest.TestCase):
    def _slots(self):
        return [
            {
                "slotId": "decor_top_left",
                "x": 40,
                "y": 80,
                "width": 180,
                "height": 150,
                "bboxAspect": 1.2,
                "position": "左上",
                "importance": "primary",
                "description": "抽象未知主题的主装饰",
                "rotation": -5,
                "zIndex": 3,
                "opacity": 0.85,
            },
            {
                "slotId": "decor_bottom_right",
                "x": 820,
                "y": 1120,
                "width": 160,
                "height": 220,
                "bboxAspect": 0.73,
                "position": "右下",
                "importance": "secondary",
                "description": "抽象未知主题的次装饰",
                "rotation": 8,
                "zIndex": 2,
                "opacity": 0.7,
            },
        ]

    def test_background_removal_inference_runs_concurrently(self):
        barrier = threading.Barrier(2)
        state_lock = threading.Lock()
        active = 0
        maximum = 0

        def fake_remove(image, **kwargs):
            nonlocal active, maximum
            with state_lock:
                active += 1
                maximum = max(maximum, active)
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                pass
            time.sleep(0.05)
            with state_lock:
                active -= 1
            return image.convert("RGBA")

        def run_removal():
            _remove_background_with_model(
                Image.new("RGB", (32, 32), (180, 80, 40))
            )

        with patch("decoration_generator._REMBG_SESSION", None), \
                patch("decoration_generator._REMBG_REQUESTED", ""), \
                patch("rembg.new_session", return_value=object()), \
                patch("rembg.remove", side_effect=fake_remove), \
                patch.dict("os.environ", {
                    "DECORATION_ALPHA_MATTING": "off",
                }, clear=False):
            workers = [threading.Thread(target=run_removal) for _ in range(2)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=5)
        self.assertEqual(maximum, 2)

    def test_detached_text_residue_is_removed_without_cropping_subject(self):
        image = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((80, 50, 220, 190), fill=(120, 80, 60, 255))
        draw.rectangle((20, 250, 280, 270), fill=(20, 20, 20, 255))
        cleaned, removed = _remove_detached_alpha_artifacts(image)
        self.assertGreater(removed, 0)
        self.assertLess(cleaned.height, 300)

    def test_keep_largest_alpha_component_discards_smaller_components(self):
        image = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle((10, 20, 149, 179), fill=(120, 80, 60, 255))
        draw.rectangle((220, 20, 279, 79), fill=(20, 20, 20, 255))
        cleaned, removed, count = _keep_largest_alpha_component(image)
        self.assertEqual(count, 2)
        self.assertGreater(removed, 0)
        self.assertEqual(cleaned.size, (140, 160))
        visible = sum(1 for value in cleaned.getchannel("A").get_flattened_data() if value > 0)
        self.assertEqual(visible, 140 * 160)
        self.assertIsNotNone(cleaned.getchannel("A").getbbox())

    def test_failed_slots_are_left_empty(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "generated"
            document = {"canvas": {"width": 1080, "height": 1440}, "elements": []}
            generation_log = {}

            def no_generation(*_args, **_kwargs):
                return None

            resolved = fill_required_decoration_slots(
                document,
                self._slots(),
                poster_prompt="一个没有任何生成结果的抽象主题",
                palette=["#f7f0df", "#c64c22", "#6f2416"],
                output_dir=output_dir,
                public_prefix="/generated/decorations/generated",
                image_generator=no_generation,
                generation_log=generation_log,
            )

            self.assertEqual(resolved, [])
            self.assertEqual(document["elements"], [])
            self.assertEqual(len(generation_log), 2)
            self.assertTrue(all(
                record["selected"]["sourceStrategy"] == "skipped"
                for record in generation_log.values()
            ))

    def test_every_slot_uses_generated_asset_when_available(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "generated"
            document = {"canvas": {"width": 1080, "height": 1440}, "elements": []}

            def generate(_slot, _prompt, _palette, directory, _prefix):
                directory.mkdir(parents=True, exist_ok=True)
                path = directory / "generated_test.png"
                Image.new("RGBA", (240, 480), (180, 70, 45, 255)).save(path)
                return {
                    "id": "generated_test",
                    "name": "生成装饰",
                    "src": f"/generated/decorations/generated/{path.name}",
                    "width": 240,
                    "height": 480,
                }

            resolved = fill_required_decoration_slots(
                document,
                self._slots(),
                poster_prompt="咖啡饮品海报",
                palette=["#f7f0df", "#c64c22", "#6f2416"],
                output_dir=output_dir,
                public_prefix="/generated/decorations/generated",
                image_generator=generate,
            )
            self.assertEqual(len(resolved), 2)
            self.assertTrue(all(
                item["sourceStrategy"] == "generated" for item in resolved
            ))
            for item in resolved:
                self.assertAlmostEqual(
                    item["width"] / item["height"],
                    0.5,
                    places=1,
                )

    def test_decoration_workers_emit_running_and_done_progress(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "generated"
            document = {"canvas": {"width": 1080, "height": 1440}, "elements": []}
            progress = []

            def generate(slot, prompt, palette, directory, prefix):
                directory.mkdir(parents=True, exist_ok=True)
                path = directory / f"{slot['slotId']}.png"
                Image.new("RGBA", (120, 120), (180, 70, 45, 255)).save(path)
                return {
                    "id": slot["slotId"],
                    "name": "生成装饰",
                    "src": f"{prefix}/{path.name}",
                    "width": 120,
                    "height": 120,
                    "sourceStrategy": "generated",
                    "validation": {"checked": True, "allowed": True},
                }

            resolved = fill_required_decoration_slots(
                document,
                self._slots(),
                poster_prompt="测试",
                slot_prompts={
                    "decor_top_left": "左侧装饰",
                    "decor_bottom_right": "右侧装饰",
                },
                palette=["#fff", "#c65d45", "#6f2416"],
                output_dir=output_dir,
                public_prefix="/generated/decorations/generated",
                image_generator=generate,
                on_progress=progress.append,
            )
            self.assertEqual(len(resolved), 2)
            self.assertEqual(
                [item["status"] for item in progress],
                ["running", "running", "done", "done"],
            )
            self.assertTrue(any("已生成装饰" in item["message"] for item in progress))

    def test_generated_image_is_downscaled_and_not_distorted(self):
        source = Image.new("RGBA", (2000, 1000), (0, 0, 0, 0))
        ImageDraw.Draw(source).ellipse((300, 200, 1700, 800), fill=(200, 80, 50, 255))
        with patch.dict("os.environ", {"AI_IMAGE_MAX_EDGE": "512"}):
            prepared = _prepare_image(
                source,
                {"width": 400, "height": 200},
            )
        self.assertIsNotNone(prepared)
        self.assertLessEqual(max(prepared.size), 512)
        self.assertLess(
            abs(prepared.width / prepared.height - 1400 / 600),
            0.1,
        )

    def test_generation_size_follows_slot_aspect_ratio(self):
        with patch.dict("os.environ", {
            "AI_IMAGE_MAX_EDGE": "1024",
            "AI_IMAGE_MIN_EDGE": "512",
        }):
            landscape = _request_size({"width": 240, "height": 120})
            portrait = _request_size({"width": 120, "height": 240})
        self.assertGreater(landscape[0], landscape[1])
        self.assertGreater(portrait[1], portrait[0])
        self.assertGreaterEqual(min(landscape), 512)
        self.assertGreaterEqual(min(portrait), 512)

    def test_generator_prompt_has_strict_no_text_and_center_rules(self):
        self.assertEqual(
            DECORATION_PROMPT_GUARD,
            "素材应位于图片正中央，边界分明，用易于抠图的纯色背景。"
            "画面文字数量必须严格为 0，任何文字内容都不可接受。",
        )

    def test_generation_prompt_uses_an_unspecified_contrasting_flat_backdrop(self):
        prompt_text = _generation_prompt(
            "一枚黄铜铆钉",
            ["#c64c22", "#6f2416", "#f7f0df"],
            1.0,
        )
        spec = json.loads(prompt_text.split("\n", 1)[1])
        requirements = "\n".join(spec["hard_requirements"])
        self.assertIn("画面文字数量必须严格为 0", prompt_text)
        self.assertIn("禁止出现任何汉字、英文字母、数字、标点", prompt_text)
        self.assertIn("严禁把素材画成海报", prompt_text)
        self.assertIn("植物图鉴", prompt_text)
        self.assertIn(DECORATION_NO_TEXT_GUARD, spec["hard_requirements"])
        self.assertIn("背景只能是一个与主体明显区分的均匀纯色", requirements)
        self.assertNotIn("细线必须连续", requirements)
        self.assertNotIn("镂空和网眼内部保持为同一背景色", requirements)
        self.assertIn("不得出现透明底、渐变", requirements)
        self.assertIn("投影、倒影", requirements)
        self.assertNotIn("#00FF00", prompt_text)
        self.assertNotIn("画面主题", spec)
        self.assertNotIn("palette", spec)
        self.assertNotIn("参考配色", prompt_text)
        self.assertIn("严禁把任何键名、标签、数字", prompt_text)

    def test_geometric_pattern_prompt_requires_closed_uniform_filled_area(self):
        prompt_text = _generation_prompt(
            "折线",
            ["#222222", "#ffffff"],
            1.0,
            kind="几何图案",
        )
        spec = json.loads(prompt_text.split("\n", 1)[1])
        requirements = "\n".join(spec["hard_requirements"])
        self.assertIn("封闭、有面积、颜色统一填充的几何图形", requirements)
        self.assertNotIn("不能是线条", requirements)
        self.assertNotIn("细线必须连续", requirements)

    def test_generation_prompt_never_exposes_main_product_context(self):
        slot = {
            "subjectPrompt": "六边形",
            "kind": "几何图案",
            "position": "中右",
            "function": "版式几何装饰",
            "visualStyle": "简洁、复古",
            "product": {
                "name": "经典留声机",
                "shape": "vertical",
                "mainColorRgb": [197, 191, 186],
            },
            "width": 430,
            "height": 904,
        }
        prompt_text = _generation_prompt(
            "六边形",
            ["#f5f2eb", "#c9d4cb", "#ffffff"],
            0.4757,
            kind="几何图案",
            slot=slot,
        )
        spec = json.loads(prompt_text.split("\n", 1)[1])
        self.assertEqual(spec["subject"]["content"], "六边形")
        self.assertEqual(spec["placement"]["region"], "中右")
        self.assertEqual(spec["placement"]["function"], "版式几何装饰")
        self.assertEqual(set(spec), {"subject", "placement", "hard_requirements"})
        self.assertNotIn("经典留声机", prompt_text)
        self.assertNotIn("留声机", prompt_text)
        self.assertNotIn("简洁、复古", prompt_text)
        self.assertNotIn("main_color_rgb", prompt_text)
        self.assertNotIn("palette", prompt_text)

    def test_real_item_prompt_puts_subject_and_kind_before_background_rules(self):
        prompt_text = _generation_prompt(
            "自然写实。一小片干燥的橄榄叶",
            ["#008000", "#90EE90", "#F5F5DC"],
            1.0,
            kind="真实物品",
            slot={
                "subjectPrompt": "一小片干燥的橄榄叶",
                "visualStyle": "自然写实",
                "product": {
                    "name": "Terra Cup",
                    "shape": "square",
                    "mainColorRgb": [107, 132, 134],
                },
                "position": "下中",
                "importance": "secondary",
                "width": 145,
                "height": 149,
            },
        )
        spec = json.loads(prompt_text.split("\n", 1)[1])
        self.assertEqual(spec["subject"]["content"], "一小片干燥的橄榄叶")
        self.assertEqual(spec["subject"]["kind"], "真实物品")
        self.assertEqual(spec["placement"]["region"], "下中")
        self.assertEqual(spec["placement"]["function"], "")
        self.assertNotIn("style", spec)
        self.assertNotIn("product", spec)
        self.assertNotIn("slot_size", spec)
        self.assertNotIn("Terra Cup", prompt_text)
        self.assertNotIn("自然写实", prompt_text)
        self.assertTrue(any(
            "单个、完整、可辨识的真实实体物品" in item
            for item in spec["hard_requirements"]
        ))
        self.assertNotIn("画面主题", spec)

    def test_semantic_validator_rejects_decorative_frame_for_real_item(self):
        response = Mock()
        response.status_code = 200
        response.ok = True
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "choices": [{
                "message": {
                    "content": (
                        '{"has_text":false,"single_subject":true,'
                        '"full_poster":false,"matches_request":false,'
                        '"is_real_object":false,"is_decorative_frame":true,'
                        '"observed_subject":"铁艺镂空框",'
                        '"reason":"不是橄榄叶"}'
                    ),
                },
            }],
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "decor.png"
            Image.new("RGBA", (64, 64), (200, 80, 50, 255)).save(path)
            with patch(
                "decoration_generator.ai_configured",
                return_value=True,
            ), patch.dict("os.environ", {
                "AI_API_URL": "https://example.test/v1",
                "AI_API_KEY": "test",
            }, clear=False), patch("requests.post", return_value=response):
                validation = _validate_decoration_asset(
                    path,
                    "自然写实。一小片干燥的橄榄叶",
                    "真实物品",
                )
        self.assertTrue(validation["checked"])
        self.assertFalse(validation["hardFailure"])
        self.assertFalse(validation["allowed"])
        self.assertTrue(validation["isDecorativeFrame"])
        self.assertEqual(validation["observedSubject"], "铁艺镂空框")

    def test_semantic_validator_accepts_loosely_related_wireframe(self):
        response = Mock()
        response.status_code = 200
        response.ok = True
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "choices": [{
                "message": {
                    "content": (
                        '{"has_text":false,"single_subject":true,'
                        '"full_poster":false,"matches_request":false,'
                        '"related_to_request":true,'
                        '"is_real_object":false,"is_decorative_frame":true,'
                        '"observed_subject":"菱形线框水晶",'
                        '"relation_reason":"仍是水晶的菱形晶体轮廓",'
                        '"reason":"线框化表现"}'
                    ),
                },
            }],
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "decor.png"
            Image.new("RGBA", (64, 64), (200, 80, 50, 255)).save(path)
            with patch(
                "decoration_generator.ai_configured",
                return_value=True,
            ), patch.dict("os.environ", {
                "AI_API_URL": "https://example.test/v1",
                "AI_API_KEY": "test",
            }, clear=False), patch("requests.post", return_value=response):
                validation = _validate_decoration_asset(
                    path,
                    "单颗多面切割水晶",
                    "装饰",
                )
        self.assertTrue(validation["allowed"])
        self.assertTrue(validation["relatedToRequest"])
        self.assertTrue(validation["isDecorativeFrame"])

    def test_semantic_validator_accepts_string_booleans_from_vision_model(self):
        response = Mock()
        response.status_code = 200
        response.ok = True
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "choices": [{
                "message": {
                    "content": (
                        '{"has_text":"false","single_subject":"true",'
                        '"full_poster":"false","matches_request":"true",'
                        '"is_real_object":"true",'
                        '"is_decorative_frame":"false",'
                        '"observed_subject":"橄榄叶","reason":"匹配"}'
                    ),
                },
            }],
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "decor.png"
            Image.new("RGBA", (64, 64), (200, 80, 50, 255)).save(path)
            with patch(
                "decoration_generator.ai_configured",
                return_value=True,
            ), patch.dict("os.environ", {
                "AI_API_URL": "https://example.test/v1",
                "AI_API_KEY": "test",
            }, clear=False), patch("requests.post", return_value=response):
                validation = _validate_decoration_asset(
                    path,
                    "一片橄榄叶",
                    "真实物品",
                )
        self.assertTrue(validation["allowed"])
        self.assertFalse(validation["hardFailure"])

    def test_frame_and_single_subject_flags_do_not_block_matching_asset(self):
        response = Mock()
        response.status_code = 200
        response.ok = True
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "choices": [{
                "message": {
                    "content": (
                        '{"has_text":false,"single_subject":false,'
                        '"full_poster":true,"matches_request":true,'
                        '"is_real_object":true,'
                        '"is_decorative_frame":false,'
                        '"observed_subject":"一片真实橄榄叶",'
                        '"reason":"主体匹配，细线由叶片结构组成"}'
                    ),
                },
            }],
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "decor.png"
            Image.new("RGBA", (64, 64), (200, 80, 50, 255)).save(path)
            with patch(
                "decoration_generator.ai_configured",
                return_value=True,
            ), patch.dict("os.environ", {
                "AI_API_URL": "https://example.test/v1",
                "AI_API_KEY": "test",
            }, clear=False), patch("requests.post", return_value=response):
                validation = _validate_decoration_asset(
                    path,
                    "一片真实橄榄叶",
                    "真实物品",
                )
        self.assertTrue(validation["allowed"])
        self.assertFalse(validation["hardFailure"])
        self.assertFalse(validation["singleSubject"])
        self.assertTrue(validation["fullPoster"])

    def test_real_item_retries_after_semantic_mismatch_and_logs_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "generated"
            document = {"canvas": {"width": 1080, "height": 1440}, "elements": []}
            slot = {
                **self._slots()[0],
                "kind": "真实物品",
                "visualStyle": "自然写实",
            }
            prompts = []

            def generate(_slot, prompt, _palette, directory, _prefix):
                prompts.append(prompt)
                attempt = len(prompts)
                directory.mkdir(parents=True, exist_ok=True)
                path = directory / f"generated_{attempt}.png"
                Image.new("RGBA", (200, 200), (180, 70, 45, 255)).save(path)
                return {
                    "id": f"generated_{attempt}",
                    "src": f"/generated/decorations/generated/{path.name}",
                    "width": 200,
                    "height": 200,
                    "sourceStrategy": "generated",
                    "validation": {
                        "checked": True,
                        "allowed": attempt == 2,
                        "hardFailure": False,
                        "reason": "不是橄榄叶" if attempt == 1 else "匹配",
                    },
                }

            generation_log = {}
            resolved = fill_required_decoration_slots(
                document,
                [slot],
                poster_prompt="当前商品：Terra Cup",
                slot_prompts={slot["slotId"]: "一片橄榄叶"},
                palette=["#008000", "#90EE90", "#F5F5DC"],
                output_dir=output_dir,
                public_prefix="/generated/decorations/generated",
                image_generator=generate,
                generation_log=generation_log,
            )

        self.assertEqual(len(prompts), 2)
        self.assertTrue(prompts[0].startswith("一片橄榄叶"))
        self.assertTrue(prompts[1].startswith("一片橄榄叶"))
        self.assertEqual(resolved[0]["sourceStrategy"], "generated")
        record = generation_log[slot["slotId"]]
        self.assertEqual(len(record["attempts"]), 2)
        self.assertFalse(record["attempts"][0]["validation"]["allowed"])
        self.assertTrue(record["attempts"][1]["validation"]["allowed"])
        self.assertEqual(record["selected"]["sourceStrategy"], "generated")

    def test_over_specified_real_item_retry_uses_simple_real_object(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "generated"
            document = {"canvas": {"width": 1080, "height": 1440}, "elements": []}
            slot = {
                **self._slots()[0],
                "kind": "真实物品",
                "visualStyle": "金属科技风",
            }
            attempts = []

            def generate(_slot, prompt, _palette, directory, _prefix):
                attempts.append({
                    "prompt": prompt,
                    "expected": _slot["subjectPrompt"],
                })
                directory.mkdir(parents=True, exist_ok=True)
                path = directory / f"generated_{len(attempts)}.png"
                Image.new("RGBA", (200, 200), (180, 70, 45, 255)).save(path)
                return {
                    "src": f"/generated/decorations/generated/{path.name}",
                    "width": 200,
                    "height": 200,
                    "validation": {
                        "checked": True,
                        "allowed": len(attempts) == 2,
                        "hardFailure": False,
                        "reason": "简化主体匹配" if len(attempts) == 2 else "过于复杂",
                    },
                }

            log = {}
            fill_required_decoration_slots(
                document,
                [slot],
                poster_prompt="当前商品：桌面摄像机",
                slot_prompts={
                    slot["slotId"]: "一个微型环形磁悬浮支架，无接触支撑",
                },
                palette=["#222222", "#aaaaaa", "#ffffff"],
                output_dir=output_dir,
                public_prefix="/generated/decorations/generated",
                image_generator=generate,
                generation_log=log,
            )

        self.assertEqual(attempts[1]["expected"], "一个微型环形支架")
        self.assertIn("真实实体物品", attempts[1]["prompt"])
        self.assertEqual(
            log[slot["slotId"]]["attempts"][1]["expectedSubject"],
            "一个微型环形支架",
        )

    def test_pure_background_uses_segmentation_instead_of_color_keying(self):
        source = Image.new("RGBA", (400, 400), (236, 232, 220, 255))
        draw = ImageDraw.Draw(source)
        draw.ellipse((80, 80, 319, 319), outline=(20, 20, 20, 255), width=10)
        draw.line((120, 200, 280, 200), fill=(20, 20, 20, 255), width=5)
        cutout = Image.new("RGBA", source.size, (0, 0, 0, 0))
        cutout_draw = ImageDraw.Draw(cutout)
        cutout_draw.ellipse((80, 80, 319, 319), outline=(20, 20, 20, 255), width=10)
        cutout_draw.line((120, 200, 280, 200), fill=(20, 20, 20, 255), width=5)
        with patch(
            "decoration_generator._remove_background_with_model",
            return_value=cutout,
        ) as remove_mock:
            prepared = _prepare_image(
                source,
                {"width": 400, "height": 400},
            )
        remove_mock.assert_called_once()
        self.assertIsNotNone(prepared)
        self.assertLess(prepared.getpixel((50, 50))[3], 64)

    def test_clean_transparent_cutout_bypasses_rembg(self):
        source = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
        ImageDraw.Draw(source).ellipse(
            (80, 40, 319, 359),
            fill=(200, 80, 50, 255),
        )
        with patch(
            "decoration_generator._remove_background_with_model",
            side_effect=AssertionError("clean alpha cutout must not invoke rembg"),
        ):
            prepared = _prepare_image(
                source,
                {"width": 400, "height": 400},
            )
        self.assertIsNotNone(prepared)
        self.assertEqual(prepared.getpixel((2, 2))[3], 0)

    def test_decoration_reuses_fallback_until_model_changes(self):
        fallback, custom = object(), object()
        factory = Mock(side_effect=[RuntimeError("unavailable"), fallback, custom])
        with patch("decoration_generator._REMBG_SESSION", None), \
                patch("decoration_generator._REMBG_REQUESTED", ""), \
                patch.dict("os.environ", {"DECORATION_REMBG_MODEL": "isnet-general-use"}):
            self.assertIs(_get_rembg_session(factory), fallback)
            self.assertIs(_get_rembg_session(factory), fallback)
            with patch.dict("os.environ", {"DECORATION_REMBG_MODEL": "birefnet-general-lite"}):
                self.assertIs(_get_rembg_session(factory), custom)
        self.assertEqual(
            [call.args[0] for call in factory.call_args_list],
            ["isnet-general-use", "u2net", "birefnet-general-lite"],
        )

    def test_decoration_background_defaults_to_isnet_without_matting(self):
        source = Image.new("RGB", (32, 32), (120, 80, 60))
        result = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        with patch.dict("os.environ", {
            "DECORATION_REMBG_MODEL": "",
        }, clear=True), patch(
            "decoration_generator._REMBG_SESSION",
            None,
        ), patch(
            "decoration_generator._REMBG_REQUESTED",
            "",
        ), patch("rembg.new_session", return_value=object()) as new_session, patch(
            "rembg.remove",
            return_value=result,
        ) as remove:
            output = _remove_background_with_model(source)
        new_session.assert_called_once_with("isnet-general-use")
        self.assertEqual(remove.call_count, 1)
        self.assertFalse(remove.call_args.kwargs["alpha_matting"])
        self.assertTrue(remove.call_args.kwargs["post_process_mask"])
        self.assertEqual(output.mode, "RGBA")

    def test_decoration_adaptive_mode_skips_matting_for_soft_mask(self):
        source = Image.new("RGB", (32, 32), (120, 80, 60))
        binary = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        ImageDraw.Draw(binary).ellipse((8, 8, 23, 23), fill=(120, 80, 60, 255))
        soft = _soften_alpha_edges(binary)
        with patch.dict("os.environ", {
            "DECORATION_REMBG_MODEL": "",
            "DECORATION_ALPHA_MATTING": "auto",
        }, clear=False), patch(
            "decoration_generator._REMBG_SESSION",
            None,
        ), patch(
            "decoration_generator._REMBG_REQUESTED",
            "",
        ), patch("rembg.new_session", return_value=object()), patch(
            "rembg.remove",
            return_value=soft,
        ) as remove:
            _remove_background_with_model(source)
        self.assertEqual(remove.call_count, 1)
        self.assertFalse(remove.call_args.kwargs["alpha_matting"])
        self.assertFalse(remove.call_args.kwargs["post_process_mask"])

    def test_long_thin_object_is_not_rejected_by_minimum_short_edge(self):
        source = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        draw = ImageDraw.Draw(source)
        draw.rectangle((246, 45, 265, 466), fill=(35, 45, 38, 255))
        prepared = _prepare_image(
            source,
            {"width": 120, "height": 480},
        )
        self.assertIsNotNone(prepared)
        self.assertGreaterEqual(max(prepared.size), 96)
        self.assertGreater(prepared.getpixel((prepared.width // 2, prepared.height // 2))[3], 0)

    def test_cutout_failure_records_the_exact_rejection_rule(self):
        source = Image.new("RGBA", (400, 400), (220, 220, 220, 255))
        diagnostics = {}
        with patch(
            "decoration_generator._remove_background_with_model",
            return_value=source,
        ):
            prepared = _prepare_image(
                source,
                {"width": 400, "height": 400},
                diagnostics=diagnostics,
            )
        self.assertIsNone(prepared)
        self.assertEqual(diagnostics["cutoutStrategy"], "rembg")
        self.assertEqual(
            diagnostics["reason"],
            "背景移除后仍有超过 90% 画布不透明",
        )

    def test_softened_alpha_contains_antialiased_boundary_values(self):
        source = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        ImageDraw.Draw(source).ellipse(
            (30, 30, 169, 169),
            fill=(80, 70, 60, 255),
        )
        softened = _soften_alpha_edges(source)
        values = {
            value
            for _, value in softened.getchannel("A").getcolors(maxcolors=100000)
        }
        self.assertTrue(any(0 < value < 255 for value in values))

    def test_opaque_background_is_not_accepted_as_a_cutout(self):
        opaque = Image.new("RGBA", (320, 320), (240, 230, 210, 255))
        cutout = Image.new("RGBA", (320, 320), (0, 0, 0, 0))
        ImageDraw.Draw(cutout).ellipse((70, 70, 250, 250), fill=(80, 150, 80, 255))
        self.assertFalse(_has_transparent_corners(opaque))
        self.assertTrue(_has_transparent_corners(cutout))


if __name__ == "__main__":
    unittest.main()
