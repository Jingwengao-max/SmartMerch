import json
import unittest
from pathlib import Path

from template_compiler import compile_analysis
from template_instantiate import instantiate_template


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
        self.assertEqual(title["content"], "冬日新品")
        self.assertEqual((title["x"], title["y"]), (86, 86))
        self.assertEqual(title["fontFamily"], "serif")
        self.assertEqual(title["textAlign"], "center")
        self.assertEqual(title["opacity"], 0.85)
        self.assertEqual(title["referenceFontSize"], 108)
        self.assertEqual(title["fontSize"], 108)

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

    def test_longer_copy_keeps_reference_size_until_it_must_shrink(self):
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
        self.assertLess(title["fontSize"], title["referenceFontSize"])
        self.assertGreaterEqual(title["fontSize"], 8)
        self.assertLessEqual(len(title["content"].splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
