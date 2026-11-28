import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw

from decoration_generator import (
    DECORATION_PROMPT_GUARD,
    _background_key_color,
    _generation_prompt,
    _has_transparent_corners,
    _prepare_image,
    _remove_flat_background,
    _request_size,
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

    def test_every_slot_is_filled_when_generation_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "generated"
            document = {"canvas": {"width": 1080, "height": 1440}, "elements": []}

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
            )

            self.assertEqual(len(resolved), 2)
            self.assertEqual(
                len([item for item in document["elements"]
                     if item["role"] == "decoration"]),
                2,
            )
            self.assertTrue(all(
                item["sourceStrategy"] == "procedural" for item in resolved
            ))
            for item in resolved:
                path = output_dir / Path(item["src"]).name
                self.assertTrue(path.is_file())
                with Image.open(path) as image:
                    self.assertEqual(image.mode, "RGBA")
                    self.assertIsNotNone(image.getchannel("A").getbbox())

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
            "素材应位于图片正中央，边界分明，用易于抠图的纯色背景。不允许有文字。",
        )

    def test_generation_prompt_forces_a_chroma_key_without_shadows(self):
        background = _background_key_color(
            ["#c64c22", "#6f2416", "#f7f0df"]
        )
        self.assertEqual(background, (0, 255, 0))
        prompt = _generation_prompt(
            "一枚黄铜铆钉",
            ["#c64c22", "#6f2416", "#f7f0df"],
            1.0,
            background,
        )
        self.assertIn("背景只能是统一的亮绿色 #00FF00", prompt)
        self.assertIn("整张画布除主体以外的每个像素", prompt)
        self.assertIn("不得改成白色、灰色、浅绿色或其他绿色", prompt)
        self.assertIn("不得出现透明底、渐变", prompt)
        self.assertIn("投影或倒影", prompt)
        self.assertIn("镂空和网眼内部必须露出同一背景色", prompt)

    def test_real_item_prompt_puts_subject_and_kind_before_background_rules(self):
        prompt = _generation_prompt(
            "自然写实。一小片干燥的橄榄叶",
            ["#008000", "#90EE90", "#F5F5DC"],
            1.0,
            (0, 255, 0),
            kind="真实物品",
        )
        self.assertTrue(prompt.startswith(
            "画面唯一主体：自然写实。一小片干燥的橄榄叶。"
        ))
        self.assertIn("单个、完整、可辨识的真实实体物品", prompt)
        self.assertIn("禁止铁艺框架、金属镂空框", prompt)
        self.assertLess(
            prompt.index("关键主体约束") if "关键主体约束" in prompt
            else prompt.index("单个、完整"),
            prompt.index("背景只能是统一的亮绿色"),
        )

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

    def test_real_item_retries_after_semantic_mismatch_and_logs_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "generated"
            document = {"canvas": {"width": 1080, "height": 1440}, "elements": []}
            slot = {
                **self._slots()[0],
                "kind": "真实物品",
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
                slot_prompts={slot["slotId"]: "自然写实。一片橄榄叶"},
                palette=["#008000", "#90EE90", "#F5F5DC"],
                output_dir=output_dir,
                public_prefix="/generated/decorations/generated",
                image_generator=generate,
                generation_log=generation_log,
            )

        self.assertEqual(len(prompts), 2)
        self.assertTrue(prompts[0].startswith("自然写实。一片橄榄叶"))
        self.assertTrue(prompts[1].startswith("唯一主体：自然写实。一片橄榄叶"))
        self.assertEqual(resolved[0]["sourceStrategy"], "generated")
        record = generation_log[slot["slotId"]]
        self.assertEqual(len(record["attempts"]), 2)
        self.assertFalse(record["attempts"][0]["validation"]["allowed"])
        self.assertTrue(record["attempts"][1]["validation"]["allowed"])
        self.assertEqual(record["selected"]["sourceStrategy"], "generated")

    def test_flat_background_inside_transparent_margin_is_removed(self):
        source = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
        draw = ImageDraw.Draw(source)
        draw.rectangle((25, 25, 374, 374), fill=(0, 255, 0, 255))
        draw.ellipse((80, 80, 319, 319), outline=(20, 20, 20, 255), width=10)
        draw.line((120, 200, 280, 200), fill=(20, 20, 20, 255), width=5)

        cleaned, key_color = _remove_flat_background(source, (0, 255, 0))

        self.assertEqual(key_color, (0, 255, 0))
        self.assertEqual(cleaned.getpixel((50, 50))[3], 0)
        self.assertEqual(cleaned.getpixel((200, 130))[3], 0)
        self.assertGreater(cleaned.getpixel((200, 200))[3], 0)
        self.assertGreater(cleaned.getpixel((80, 200))[3], 0)
        pixels = np.asarray(cleaned, dtype=np.int16)
        residual = (
            pixels[..., 3] > 16
        ) & (
            np.sqrt(np.sum((pixels[..., :3] - np.asarray([0, 255, 0])) ** 2, axis=-1))
            <= 26
        )
        self.assertEqual(int(np.count_nonzero(residual)), 0)
        prepared = _prepare_image(
            source,
            {"width": 400, "height": 400},
            expected_background=(0, 255, 0),
        )
        self.assertIsNotNone(prepared)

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

    def test_long_thin_object_is_not_rejected_by_minimum_short_edge(self):
        source = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        draw = ImageDraw.Draw(source)
        draw.rectangle((0, 0, 511, 511), fill=(0, 255, 0, 255))
        draw.rectangle((246, 45, 265, 466), fill=(35, 45, 38, 255))
        prepared = _prepare_image(
            source,
            {"width": 120, "height": 480},
            expected_background=(0, 255, 0),
        )
        self.assertIsNotNone(prepared)
        self.assertGreaterEqual(max(prepared.size), 96)
        self.assertGreater(prepared.getpixel((prepared.width // 2, prepared.height // 2))[3], 0)

    def test_opaque_background_is_not_accepted_as_a_cutout(self):
        opaque = Image.new("RGBA", (320, 320), (240, 230, 210, 255))
        cutout = Image.new("RGBA", (320, 320), (0, 0, 0, 0))
        ImageDraw.Draw(cutout).ellipse((70, 70, 250, 250), fill=(80, 150, 80, 255))
        self.assertFalse(_has_transparent_corners(opaque))
        self.assertTrue(_has_transparent_corners(cutout))


if __name__ == "__main__":
    unittest.main()
