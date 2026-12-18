import json
import unittest
from pathlib import Path

from template_compiler import compile_analysis
from template_instantiate import instantiate_template
from text_box import text_box_report


ROOT = Path(__file__).resolve().parent


class TemplateInstantiateTests(unittest.TestCase):
    def setUp(self):
        analysis = json.loads(
            (ROOT / "training" / "template_analysis_sample.json").read_text(
                encoding="utf-8"
            )
        )
        self.template = compile_analysis(
            analysis, template_id="template_sample", name="秋日模板"
        )

    def test_instantiates_existing_poster_document(self):
        document = instantiate_template(
            self.template,
            {
                "title": "冬日新品",
                "feature": "层层酥脆 奶香浓郁",
                "footer": "WINTER COLLECTION",
            },
            product_url="/generated/product.png",
            background_url="/generated/background.jpg",
            product_size=(800, 800),
        )
        self.assertEqual(document["templateId"], "template_sample")
        self.assertEqual(document["canvas"]["backgroundImage"], "/generated/background.jpg")
        self.assertEqual(document["productName"], "冬日新品")
        self.assertEqual(len(document["elements"]), 4)

        title = next(item for item in document["elements"] if item["id"] == "title")
        self.assertEqual(title["content"], "冬日\n新品")
        self.assertEqual((title["x"], title["y"]), (86, 86))
        self.assertEqual(title["fontFamily"], "serif")
        self.assertEqual(title["textAlign"], "center")
        self.assertEqual(title["opacity"], 0.85)
        self.assertEqual(title["referenceFontSize"], 108)
        self.assertLess(title["fontSize"], title["referenceFontSize"])
        self.assertEqual(title["lineAlignments"], ["justify", "justify"])
        self.assertEqual(title["sourceContent"], "冬日新品")
        self.assertTrue(title["autoReflow"])
        self.assertEqual(title["preferredFontSize"], title["fontSize"])
        body = next(item for item in document["elements"] if item["id"] == "feature")
        self.assertEqual(body["sourceContent"], "层层酥脆 奶香浓郁")
        self.assertTrue(body["autoReflow"])
        self.assertEqual(body["preferredFontSize"], body["fontSize"])

    def test_rotated_template_layer_produces_rotated_element(self):
        title_layer = next(
            layer for layer in self.template["layers"]
            if layer["id"] == "title"
        )
        title_layer["rotation"] = 23.5
        document = instantiate_template(
            self.template,
            {
                "title": "旋转标题",
                "feature": "清晰稳定",
                "footer": "ROTATED",
            },
            product_url="/generated/product.png",
            background_url="/generated/background.jpg",
        )
        title = next(item for item in document["elements"] if item["id"] == "title")
        self.assertEqual(title["rotation"], 23.5)

    def test_vertical_writing_mode_reaches_poster_element(self):
        title_layer = next(
            layer for layer in self.template["layers"]
            if layer["id"] == "title"
        )
        title_layer["style"]["writingMode"] = "vertical"
        document = instantiate_template(
            self.template,
            {"title": "上下左右", "feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
        )
        title = next(item for item in document["elements"] if item["id"] == "title")
        self.assertEqual(title["writingMode"], "vertical")
        self.assertEqual(title["fontSize"], title["referenceFontSize"])

    def test_replaces_product_and_recovers_area_when_aspect_is_very_different(self):
        document = instantiate_template(
            self.template,
            {"title": "新品", "feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
            product_size=(400, 800),
            product_visible_ratio=0.78,
        )
        product = next(item for item in document["elements"] if item["role"] == "product")
        self.assertEqual(product["src"], "/generated/new_product.png")
        self.assertEqual(product["productLayout"], "area-adapted")
        self.assertAlmostEqual(product["width"] / product["height"], 0.5, places=2)
        box_left = round(0.24 * 1080)
        box_top = round(0.28 * 1440)
        box_width = round(0.56 * 1080)
        box_height = round(0.46 * 1440)
        box_area = box_width * box_height
        visible_area = product["width"] * product["height"] * 0.78
        self.assertLessEqual(visible_area, box_area)
        self.assertEqual(product["y"] + product["height"], box_top + box_height)
        self.assertEqual(
            product["x"] + product["width"] // 2,
            box_left + box_width // 2,
        )

    def test_product_uses_strict_contain_when_area_is_already_large_enough(self):
        document = instantiate_template(
            self.template,
            {"title": "新品", "feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
            product_size=(550, 600),
        )
        product = next(item for item in document["elements"] if item["role"] == "product")
        self.assertEqual(product["productLayout"], "strict")
        self.assertAlmostEqual(product["width"] / product["height"], 550 / 600, places=2)

    def test_background_color_fallback(self):
        self.template["background"]["color"] = "#123456"
        self.template["style"]["palette"] = ["#ffffff"]
        document = instantiate_template(
            self.template,
            {"title": "新品", "feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
        )
        self.assertEqual(document["canvas"]["backgroundColor"], "#123456")
        self.assertNotIn("backgroundImage", document["canvas"])

    def test_preserves_editable_background_texture_settings(self):
        self.template["background"].update({
            "color": "#f5f0e6",
            "texture": "linen",
            "textureIntensity": 0.18,
            "textureScale": 1.6,
        })
        document = instantiate_template(
            self.template,
            {"title": "新品", "feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
        )
        self.assertEqual(document["canvas"]["backgroundTexture"], "linen")
        self.assertEqual(
            document["canvas"]["backgroundTextureIntensity"],
            0.18,
        )
        self.assertEqual(document["canvas"]["backgroundTextureScale"], 1.6)

    def test_color_block_shape_keeps_exact_fill_and_geometry(self):
        self.template["layers"].append({
            "id": "color-block",
            "type": "shape",
            "role": "colorBlock",
            "bbox": [0.7, 0.1, 0.2, 0.3],
            "rotation": 12.5,
            "zIndex": 3,
            "opacity": 0.72,
            "style": {"shape": "rect", "fill": "#416b82"},
        })
        document = instantiate_template(
            self.template,
            {"title": "新品", "feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
        )
        block = next(item for item in document["elements"] if item["id"] == "color-block")
        self.assertEqual(block["type"], "shape")
        self.assertEqual(block["fill"], "#416b82")
        self.assertEqual(block["rotation"], 12.5)
        self.assertAlmostEqual(block["opacity"], 0.72)

    def test_color_block_matching_background_uses_uploaded_product_color(self):
        self.template["background"]["color"] = "#f2eadf"
        self.template["layers"].append({
            "id": "color-block",
            "type": "shape",
            "role": "colorBlock",
            "bbox": [0.7, 0.1, 0.2, 0.3],
            "zIndex": 3,
            "opacity": 1,
            "style": {"shape": "rect", "fill": "#f2eadf"},
        })
        document = instantiate_template(
            self.template,
            {"title": "新品", "feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
            product_color="#176aaf",
        )
        block = next(item for item in document["elements"] if item["id"] == "color-block")
        self.assertEqual(block["fill"], "#176aaf")
        self.assertEqual(document["productColor"], "#176aaf")

    def test_missing_copy_does_not_fall_back_to_reference_poster_text(self):
        template = json.loads(json.dumps(self.template))
        title_layer = next(
            layer for layer in template["layers"] if layer["id"] == "title"
        )
        title_layer["defaultText"] = "REFERENCE POSTER BRAND"
        document = instantiate_template(
            template,
            {"feature": "当前商品卖点"},
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
        )
        self.assertFalse(any(
            item.get("content") == "REFERENCE POSTER BRAND"
            for item in document["elements"]
        ))

    def test_all_non_title_text_uses_one_body_font(self):
        document = instantiate_template(
            self.template,
            {
                "title": "桌面式智能摄像设备",
                "feature": "清晰稳定",
                "footer": "SMART DEVICE",
            },
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
        )
        body_texts = [
            item for item in document["elements"]
            if item.get("type") == "text" and item.get("fontScope") == "body"
        ]
        self.assertTrue(body_texts)
        self.assertEqual(len({item["fontFamily"] for item in body_texts}), 1)
        self.assertEqual(
            body_texts[0]["fontFamily"],
            document["typography"]["bodyFont"]["fontId"],
        )

    def test_horizontal_title_uses_fixed_rows_and_fits_box(self):
        document = instantiate_template(
            self.template,
            {
                "title": "桌面式智能摄像设备",
                "feature": "广角覆盖无死角 精准追踪不偏移 日夜清晰",
                "footer": "SMART HOME CAMERA",
            },
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
        )
        title = next(
            item for item in document["elements"]
            if item.get("id") == "title"
        )
        self.assertTrue(title["preserveReferenceFontSize"])
        self.assertEqual(
            [len(line) for line in title["content"].splitlines()],
            [3, 3, 3],
        )
        self.assertTrue(text_box_report(title)["fits"])

    def test_manual_title_newlines_are_preserved_without_auto_justification(self):
        document = instantiate_template(
            self.template,
            {
                "title": "智听\n新体验",
                "feature": "卖点",
                "footer": "底部",
            },
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
        )
        title = next(
            item for item in document["elements"]
            if item.get("id") == "title"
        )
        self.assertEqual(title["content"], "智听\n新体验")
        self.assertEqual(title["sourceContent"], "智听\n新体验")
        self.assertEqual(title["lineSpacings"], [0.0, 0.0])
        self.assertEqual(title["lineAlignments"], ["center", "center"])

    def test_skips_image_regions_without_extracted_assets(self):
        template = json.loads(json.dumps(self.template))
        template["layers"].append({
            "id": "decoration-placeholder",
            "type": "image",
            "role": "decoration",
            "bbox": [0.7, 0.1, 0.1, 0.1],
            "zIndex": 2,
            "assetId": None,
        })
        document = instantiate_template(
            template,
            {"title": "新品", "feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
        )
        self.assertFalse(any(
            item["id"] == "decoration-placeholder" for item in document["elements"]
        ))

    def test_keeps_uploaded_editor_image_and_crop(self):
        template = json.loads(json.dumps(self.template))
        template["layers"].append({
            "id": "uploaded-ornament",
            "type": "image",
            "role": "decoration",
            "bbox": [0.7, 0.1, 0.1, 0.1],
            "zIndex": 2,
            "assetId": "/generated/editor_assets/ornament.png",
            "crop": {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6},
        })
        document = instantiate_template(
            template,
            {"title": "新品", "feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
        )
        ornament = next(
            item for item in document["elements"]
            if item["id"] == "uploaded-ornament"
        )
        self.assertEqual(
            ornament["src"],
            "/generated/editor_assets/ornament.png",
        )
        self.assertEqual(
            ornament["crop"],
            {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6},
        )

    def test_longer_copy_keeps_fixed_title_distribution(self):
        document = instantiate_template(
            self.template,
            {
                "title": "桌面式智能摄像设备",
                "feature": "卖点",
                "footer": "底部",
            },
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
        )
        title = next(item for item in document["elements"] if item["id"] == "title")
        self.assertEqual(title["referenceFontSize"], 108)
        self.assertLessEqual(title["fontSize"], title["referenceFontSize"])
        self.assertEqual(
            [len(line) for line in title["content"].splitlines()],
            [3, 3, 3],
        )

    def test_user_default_text_is_used_when_content_is_empty(self):
        title_layer = next(
            layer for layer in self.template["layers"]
            if layer["id"] == "title"
        )
        title_layer["defaultText"] = "默认标题"
        title_layer["defaultTextEdited"] = True
        document = instantiate_template(
            self.template,
            {"feature": "卖点", "footer": "底部"},
            product_url="/generated/new_product.png",
            background_url="/generated/background.jpg",
        )
        title = next(item for item in document["elements"] if item["id"] == "title")
        self.assertEqual(title["content"].replace("\n", ""), "默认标题")


if __name__ == "__main__":
    unittest.main()
