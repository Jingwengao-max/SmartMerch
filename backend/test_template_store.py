import json
import tempfile
import unittest
from pathlib import Path

from template_compiler import compile_analysis
from template_store import (
    delete_template,
    list_templates,
    load_template,
    save_template,
    validate_template,
)


ROOT = Path(__file__).resolve().parent


class TemplateStoreTests(unittest.TestCase):
    def setUp(self):
        analysis = json.loads(
            (ROOT / "training" / "template_analysis_sample.json").read_text(
                encoding="utf-8"
            )
        )
        analysis["sourceUrl"] = "/generated/analysis/sample/source.jpg"
        self.template = compile_analysis(analysis, "template_sample", "秋日模板")

    def test_save_and_load_template(self):
        with tempfile.TemporaryDirectory() as temporary:
            base_dir = Path(temporary)
            saved = save_template(self.template, base_dir)
            self.assertEqual(saved["templateId"], "template_sample")
            loaded = load_template("template_sample", base_dir)
            self.assertEqual(loaded["name"], "秋日模板")
            self.assertEqual(loaded["background"]["mode"], "solid")
            self.assertEqual(loaded["background"]["color"], "#f7f0df")
            self.assertNotIn("sourceUrl", loaded["background"])

    def test_list_templates_returns_summary(self):
        with tempfile.TemporaryDirectory() as temporary:
            base_dir = Path(temporary)
            self.template["background"].update({
                "texture": "concrete",
                "textureIntensity": 0.14,
                "textureScale": 1.5,
            })
            save_template(self.template, base_dir)
            summaries = list_templates(base_dir)
            self.assertEqual(len(summaries), 1)
            self.assertEqual(summaries[0]["fieldCount"], 4)
            self.assertEqual(summaries[0]["layerCount"], 4)
            self.assertEqual(summaries[0]["backgroundColor"], "#f7f0df")
            self.assertEqual(summaries[0]["backgroundTexture"], "concrete")
            self.assertEqual(summaries[0]["backgroundTextureIntensity"], 0.14)
            self.assertEqual(summaries[0]["backgroundTextureScale"], 1.5)

    def test_rejects_unsafe_template_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(ValueError):
                save_template(self.template, Path(temporary), "../outside")

    def test_delete_removes_template_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            base_dir = Path(temporary)
            save_template(self.template, base_dir)
            self.assertEqual(delete_template("template_sample", base_dir), "template_sample")
            self.assertFalse((base_dir / "template_sample").exists())
            self.assertEqual(list_templates(base_dir), [])

    def test_delete_rejects_missing_and_unsafe_ids(self):
        with tempfile.TemporaryDirectory() as temporary:
            base_dir = Path(temporary)
            with self.assertRaises(FileNotFoundError):
                delete_template("missing", base_dir)
            with self.assertRaises(ValueError):
                delete_template("../outside", base_dir)

    def test_validation_accepts_layer_and_style_edits(self):
        template = json.loads(json.dumps(self.template))
        template["layers"][0]["bbox"] = [0.1, 0.1, 0.4, 0.2]
        template["layers"][0]["zIndex"] = 9
        template["style"]["adjectives"] = ["温暖", "克制", "自然"]
        template["generationPrompt"] = "整体暖色纸感，商品居中。"
        validate_template(template)

    def test_validation_allows_partial_bleed_when_center_is_inside(self):
        template = json.loads(json.dumps(self.template))
        template["layers"][0]["bbox"] = [-0.08, 0.1, 0.4, 0.2]
        validate_template(template)

    def test_validation_rejects_bbox_out_of_canvas(self):
        template = json.loads(json.dumps(self.template))
        template["layers"][0]["bbox"] = [0.9, 0.9, 0.5, 0.5]
        with self.assertRaises(ValueError):
            validate_template(template)

    def test_validation_rejects_duplicate_layer_id(self):
        template = json.loads(json.dumps(self.template))
        template["layers"][1]["id"] = template["layers"][0]["id"]
        with self.assertRaises(ValueError):
            validate_template(template)

    def test_validation_rejects_too_many_adjectives(self):
        template = json.loads(json.dumps(self.template))
        template["style"]["adjectives"] = ["a", "b", "c", "d", "e", "f"]
        with self.assertRaises(ValueError):
            validate_template(template)


if __name__ == "__main__":
    unittest.main()
