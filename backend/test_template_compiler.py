import json
import unittest
from pathlib import Path

from template_compiler import compile_analysis, normalize_template


ROOT = Path(__file__).resolve().parent


class TemplateCompilerTests(unittest.TestCase):
    def setUp(self):
        self.analysis = json.loads(
            (ROOT / "training" / "template_analysis_sample.json").read_text(
                encoding="utf-8"
            )
        )

    def test_compiles_analysis_into_template(self):
        template = compile_analysis(
            self.analysis, template_id="template_sample", name="秋日模板"
        )
        self.assertEqual(template["schemaVersion"], 1)
        self.assertEqual(template["templateId"], "template_sample")
        self.assertEqual(template["canvas"], {"width": 1080, "height": 1440})
        self.assertEqual(len(template["layers"]), 4)
        self.assertEqual(template["source"]["analysisId"], "analysis_sample_001")
        self.assertNotIn("generationPrompt", template)
        self.assertEqual(template["style"]["adjectives"][:2], ["温暖", "复古"])
        self.assertEqual(template["decorations"], [])

    def test_creates_dynamic_fields_and_bindings(self):
        template = compile_analysis(self.analysis)
        fields = {field["key"]: field for field in template["fields"]}
        self.assertEqual(set(fields), {"product", "title", "feature", "footer"})
        title = next(layer for layer in template["layers"] if layer["id"] == "title")
        self.assertEqual(title["bindTo"], "title")
        self.assertEqual(title["opacity"], 0.85)
        self.assertEqual(title["style"]["referenceFontSize"], 108)
        self.assertEqual(fields["title"]["maxChars"], 9)
        self.assertTrue(fields["product"]["required"])

    def test_compiles_background_as_solid_color_and_preserves_review_flags(self):
        template = compile_analysis(self.analysis)
        self.assertEqual(template["background"]["mode"], "solid")
        self.assertEqual(template["background"]["color"], "#f7f0df")
        self.assertNotIn("sourceUrl", template["background"])
        self.assertNotIn("cleanupMasks", template["background"])
        self.assertNotIn("sourceUrl", template["source"])
        feature = next(layer for layer in template["layers"] if layer["id"] == "feature")
        self.assertTrue(feature["reviewRequired"])
        feature_constraint = next(
            item for item in template["constraints"] if item["target"] == "feature"
        )
        self.assertEqual(feature_constraint["safeBBox"], feature["bbox"])

    def test_rejects_invalid_normalized_bbox(self):
        broken = json.loads(json.dumps(self.analysis))
        broken["observations"][0]["bbox"] = [20, 40, 200, 100]
        with self.assertRaises(ValueError):
            compile_analysis(broken)

    def test_normalizes_legacy_decoration_and_font_metadata(self):
        template = {
            "canvas": {"width": 630, "height": 930},
            "decorations": [{"id": "deco-1", "function": "强调", "kind": "几何图形"}],
            "constraints": [
                {"target": "title", "maxFontSize": 220},
                {"target": "deco-2", "maxFontSize": 220},
            ],
            "layers": [
                {
                    "id": "title",
                    "type": "text",
                    "role": "title",
                    "bbox": [0.06, 0.09, 0.85, 0.25],
                    "style": {
                        "fontSize": 288,
                        "referenceFontSize": 288,
                        "fontSizeSource": "vision",
                        "lineHeight": 340,
                    },
                },
                {
                    "id": "deco-1",
                    "type": "image",
                    "role": "decoration",
                    "bbox": [0.1, 0.1, 0.2, 0.2],
                    "description": "几何星形",
                    "assetId": "/generated/old-source.png",
                },
                {
                    "id": "deco-2",
                    "type": "image",
                    "role": "decoration",
                    "bbox": [0.7, 0.7, 0.2, 0.2],
                    "description": "新鲜薄荷叶",
                    "assetId": None,
                },
            ],
        }
        normalized = normalize_template(template)
        self.assertEqual(len(normalized["decorations"]), 2)
        self.assertEqual(
            [item["id"] for item in normalized["decorations"]],
            ["decoration_1", "decoration_2"],
        )
        self.assertTrue(all(
            layer.get("assetId") is None
            for layer in normalized["layers"]
            if layer.get("role") == "decoration"
        ))
        decorations = [
            layer for layer in normalized["layers"]
            if layer.get("role") == "decoration"
        ]
        self.assertEqual(decorations[0]["description"], "主标题左侧的主装饰物")
        self.assertEqual(decorations[1]["description"], "主标题右下角的装饰物")
        self.assertIn(
            "decoration_2",
            {item["target"] for item in normalized["constraints"]},
        )
        title = normalized["layers"][0]
        self.assertEqual(title["style"]["fontSize"], 220)
        self.assertEqual(title["style"]["referenceFontSize"], 220)
        self.assertEqual(title["style"]["reportedFontSize"], 288)
        self.assertEqual(title["style"]["fontSizeSource"], "vision-clamped-to-bbox")

    def test_keeps_decoration_bbox_as_a_reusable_slot(self):
        analysis = json.loads(json.dumps(self.analysis))
        analysis["observations"].append({
            "id": "decoration-slot",
            "type": "image",
            "role": "decoration",
            "description": "右侧的干燥花束",
            "importance": "secondary",
            "bbox": [0.72, 0.12, 0.14, 0.18],
            "zIndex": 2,
            "assetId": "pixels-from-reference-poster",
        })
        template = compile_analysis(analysis)
        decoration = next(
            item for item in template["layers"]
            if item.get("role") == "decoration"
        )
        self.assertEqual(decoration["id"], "decoration_1")
        self.assertEqual(decoration["slot"], "decoration")
        self.assertIsNone(decoration["assetId"])
        self.assertEqual(decoration["bbox"], [0.72, 0.12, 0.14, 0.18])
        self.assertEqual(decoration["description"], "主标题右下角的装饰物")
        self.assertEqual(decoration["importance"], "secondary")


if __name__ == "__main__":
    unittest.main()
