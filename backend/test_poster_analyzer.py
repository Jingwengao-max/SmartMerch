import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from poster_analyzer import (
    ANALYSIS_PROMPT,
    analyze_reference,
    _edge_background_color,
    _normalize_bbox,
    _normalize_rotation,
    _normalize_text_style,
    _prepare_vision_image,
)


class PosterAnalyzerTests(unittest.TestCase):
    def test_explicit_corner_object(self):
        self.assertEqual(
            _normalize_bbox({"left": 0.2, "top": 0.1, "right": 0.8, "bottom": 0.5}),
            [0.2, 0.1, 0.6, 0.4],
        )

    def test_explicit_xywh_object(self):
        self.assertEqual(
            _normalize_bbox({"x": 0.2, "y": 0.1, "width": 0.6, "height": 0.4}),
            [0.2, 0.1, 0.6, 0.4],
        )

    def test_legacy_xywh_array(self):
        self.assertEqual(_normalize_bbox([0.1, 0.2, 0.3, 0.4]), [0.1, 0.2, 0.3, 0.4])

    def test_vision_corner_array_is_recognized(self):
        self.assertEqual(
            _normalize_bbox([0.205, 0.035, 0.825, 0.08]),
            [0.205, 0.035, 0.62, 0.045],
        )

    def test_invalid_or_empty_box(self):
        self.assertIsNone(_normalize_bbox([0.4, 0.4, 0.4, 0.7]))
        self.assertIsNone(_normalize_bbox("bad"))

    def test_prompt_requires_rotation_detection(self):
        self.assertIn("必须检查每个文字、商品、Logo 和装饰是否倾斜", ANALYSIS_PROMPT)
        self.assertIn("顺时针为正、逆时针为负", ANALYSIS_PROMPT)
        self.assertIn("bbox 表示旋转前的元素自身矩形", ANALYSIS_PROMPT)
        self.assertIn("colorBlock/geometricPattern", ANALYSIS_PROMPT)
        self.assertNotIn("environmentBackground", ANALYSIS_PROMPT)
        self.assertNotIn("productSupport", ANALYSIS_PROMPT)

    def test_rotation_is_wrapped_to_signed_degrees(self):
        self.assertEqual(_normalize_rotation(-17.54), -17.5)
        self.assertEqual(_normalize_rotation(370), 10.0)
        self.assertEqual(_normalize_rotation(180), -180.0)
        self.assertEqual(_normalize_rotation("bad"), 0.0)

    def test_text_style_is_normalized_for_editor(self):
        style = _normalize_text_style({
            "style": {
                "fontCategory": "宋体",
                "fontSize": 72,
                "fontWeight": 900,
                "color": "#c64c22",
                "textAlign": "center",
            },
        }, [0.1, 0.2, 0.5, 0.1], 1440)
        self.assertEqual(style["fontId"], "serif")
        self.assertEqual(style["fontSize"], 72)
        self.assertEqual(style["referenceFontSize"], 72)
        self.assertEqual(style["fontSizeSource"], "vision")
        self.assertEqual(style["fontWeight"], 900)
        self.assertEqual(style["color"], "#c64c22")
        self.assertEqual(style["textAlign"], "center")
        self.assertEqual(style["writingMode"], "horizontal")

    def test_narrow_tall_text_box_defaults_to_vertical_writing(self):
        style = _normalize_text_style({
            "style": {"fontSize": 80},
        }, [0.1, 0.1, 0.12, 0.55], 1440)
        self.assertEqual(style["writingMode"], "vertical")
        self.assertEqual(style["fontSize"], 80)

    def test_explicit_horizontal_mode_wins_over_tall_bbox(self):
        style = _normalize_text_style({
            "text": "横向标题",
            "style": {
                "fontSize": 72,
                "writingMode": "horizontal",
            },
        }, [0.1, 0.1, 0.25, 0.55], 1440, 1080)
        self.assertEqual(style["writingMode"], "horizontal")
        self.assertEqual(style["writingModeSource"], "vision")

    def test_missing_mode_prefers_horizontal_when_copy_can_fit(self):
        style = _normalize_text_style({
            "text": "横向标题",
            "style": {"fontSize": 80},
        }, [0.1, 0.1, 0.12, 0.55], 1440, 1080)
        self.assertEqual(style["writingMode"], "horizontal")
        self.assertEqual(style["writingModeSource"], "inferred")

    def test_prepares_downscaled_vision_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "poster.png"
            Image.new("RGBA", (2400, 3200), (250, 240, 220, 255)).save(source)
            vision_path, size = _prepare_vision_image(source, 1280)
            try:
                self.assertEqual(size, (960, 1280))
                self.assertTrue(vision_path.is_file())
                with Image.open(vision_path) as copied:
                    self.assertEqual(copied.size, (960, 1280))
            finally:
                vision_path.unlink(missing_ok=True)
            self.assertTrue(source.is_file())

    def test_decoration_ids_and_descriptions_are_semantic_neutral(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "poster.png"
            Image.new("RGB", (630, 930), (248, 235, 201)).save(source)
            raw = {
                "style": {
                    "adjectives": ["清新", "明快", "自然", "轻盈", "年轻"],
                    "category": "清新",
                    "palette": ["#008000", "#90EE90", "#F5F5DC"],
                    "tone": "清爽",
                },
                "background": {"color": "#f8ebc9", "description": ""},
                "generationPrompt": "",
                "decorations": [
                    {"id": "deco-star", "function": "强调", "kind": "几何图形"},
                    {"id": "deco-mint", "function": "点缀", "kind": "真实物品"},
                ],
                "observations": [
                    {
                        "id": "title",
                        "type": "text",
                        "roleCandidate": "title",
                        "text": "气泡青柠",
                        "bbox": {"left": 0.06, "top": 0.09, "right": 0.9, "bottom": 0.3},
                        "rotation": 370,
                    },
                    {
                        "id": "product",
                        "type": "image",
                        "roleCandidate": "product",
                        "text": "",
                        "bbox": {"left": 0.3, "top": 0.35, "right": 0.7, "bottom": 0.85},
                    },
                    {
                        "id": "deco-star",
                        "type": "image",
                        "roleCandidate": "decoration",
                        "description": "绿色星形",
                        "bbox": {"left": 0.35, "top": 0.01, "right": 0.65, "bottom": 0.06},
                    },
                    {
                        "id": "deco-mint",
                        "type": "image",
                        "roleCandidate": "decoration",
                        "description": "新鲜薄荷叶",
                        "bbox": {"left": 0.72, "top": 0.7, "right": 0.85, "bottom": 0.85},
                    },
                ],
            }
            with patch("poster_analyzer.ai_configured", return_value=True), \
                    patch("poster_analyzer._call_vision", return_value=raw):
                analysis = analyze_reference(source)
        decoration_ids = [
            item["id"] for item in analysis["observations"]
            if item["roleCandidate"] == "decoration"
        ]
        self.assertEqual(decoration_ids, ["decoration_1", "decoration_2"])
        self.assertEqual(
            [item["id"] for item in analysis["decorations"]],
            ["decoration_1", "decoration_2"],
        )
        self.assertTrue(all(
            item["description"] == ""
            for item in analysis["observations"]
            if item["roleCandidate"] == "decoration"
        ))
        title = next(
            item for item in analysis["observations"]
            if item["roleCandidate"] == "title"
        )
        self.assertEqual(title["rotation"], 10.0)

    def test_estimates_background_from_border_pixels(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "poster.png"
            image = Image.new("RGB", (160, 200), (246, 239, 218))
            for y in range(55, 145):
                for x in range(35, 125):
                    image.putpixel((x, y), (28, 28, 28))
            image.save(source)
            color = _edge_background_color(source)
            self.assertEqual(color, "#f6efda")

    def test_color_block_samples_original_fill_color(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "poster.png"
            Image.new("RGB", (120, 160), (51, 102, 153)).save(source)
            raw = {
                "style": {
                    "adjectives": ["简洁", "平静", "现代", "克制", "清晰"],
                    "palette": ["#336699"],
                },
                "background": {"color": "#ffffff"},
                "decorations": [],
                "observations": [{
                    "id": "block",
                    "type": "image",
                    "roleCandidate": "colorBlock",
                    "bbox": {"left": 0.2, "top": 0.2, "right": 0.6, "bottom": 0.5},
                }],
            }
            with patch("poster_analyzer.ai_configured", return_value=True), \
                    patch("poster_analyzer._call_vision", return_value=raw):
                analysis = analyze_reference(source)
        self.assertEqual(analysis["observations"][0]["fill"], "#336699")

    def test_color_block_uses_product_color_when_raw_fill_matches_background(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "poster.png"
            image = Image.new("RGB", (160, 200), (245, 242, 225))
            for y in range(30, 90):
                for x in range(20, 80):
                    image.putpixel((x, y), (196, 34, 42))
            image.save(source)
            raw = {
                "style": {
                    "adjectives": ["简洁", "温暖", "现代", "克制", "清晰"],
                    "palette": ["#c4222a", "#f5f2e1"],
                },
                "background": {"color": "#f5f2e1"},
                "decorations": [],
                "observations": [
                    {
                        "id": "product",
                        "type": "image",
                        "roleCandidate": "product",
                        "bbox": {
                            "left": 0.125,
                            "top": 0.15,
                            "right": 0.5,
                            "bottom": 0.45,
                        },
                    },
                    {
                        "id": "block",
                        "type": "image",
                        "roleCandidate": "colorBlock",
                        "bbox": {
                            "left": 0.62,
                            "top": 0.15,
                            "right": 0.9,
                            "bottom": 0.45,
                        },
                        "style": {"fill": "#f5f2e1"},
                    },
                ],
            }
            with patch("poster_analyzer.ai_configured", return_value=True), \
                    patch("poster_analyzer._call_vision", return_value=raw):
                analysis = analyze_reference(source)
        block = next(
            item for item in analysis["observations"]
            if item["id"] == "block"
        )
        self.assertEqual(block["fill"], "#c4222a")
        self.assertEqual(analysis["style"]["productColor"], "#c4222a")


if __name__ == "__main__":
    unittest.main()
