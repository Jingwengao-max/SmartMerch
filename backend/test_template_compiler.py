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
        self.assertEqual(title["defaultText"], "")
        self.assertEqual(fields["title"]["maxChars"], 9)

    def test_preserves_analysis_rotation_for_generated_layers(self):
        analysis = json.loads(
            (ROOT / "training" / "template_analysis_sample.json").read_text(
                encoding="utf-8"
            )
        )
        analysis["observations"][0]["rotation"] = -17.5
        template = compile_analysis(analysis)
        layer = next(
            item for item in template["layers"]
            if item["id"] == analysis["observations"][0]["id"]
        )
        self.assertEqual(layer["rotation"], -17.5)

    def test_compiles_background_as_solid_color_and_preserves_review_flags(self):
        template = compile_analysis(self.analysis)
        self.assertEqual(template["background"]["mode"], "solid")
        self.assertEqual(template["background"]["color"], "#f7f0df")
        self.assertEqual(template["background"]["texture"], "none")
        self.assertNotIn("sourceUrl", template["background"])
        self.assertNotIn("cleanupMasks", template["background"])
        self.assertNotIn("sourceUrl", template["source"])
        feature = next(layer for layer in template["layers"] if layer["id"] == "feature")
        self.assertTrue(feature["reviewRequired"])
        feature_constraint = next(
            item for item in template["constraints"] if item["target"] == "feature"
        )
        self.assertEqual(feature_constraint["safeBBox"], feature["bbox"])

    def test_preserves_background_texture_settings(self):
        analysis = json.loads(json.dumps(self.analysis))
        analysis["background"].update({
            "texture": "linen",
            "textureIntensity": 0.16,
            "textureScale": 1.8,
        })
        template = compile_analysis(analysis)
        self.assertEqual(template["background"]["texture"], "linen")
        self.assertEqual(template["background"]["textureIntensity"], 0.16)
        self.assertEqual(template["background"]["textureScale"], 1.8)

    def test_preserves_vertical_writing_mode(self):
        analysis = json.loads(json.dumps(self.analysis))
        title = next(
            item for item in analysis["observations"]
            if item.get("id") == "title"
        )
        title["bbox"] = [0.1, 0.1, 0.12, 0.62]
        title["style"]["writingMode"] = "vertical"
        template = compile_analysis(analysis)
        layer = next(item for item in template["layers"] if item["id"] == title["id"])
        self.assertEqual(layer["style"]["writingMode"], "vertical")

    def test_tall_horizontal_text_is_not_reinterpreted_as_vertical(self):
        analysis = json.loads(json.dumps(self.analysis))
        title = next(
            item for item in analysis["observations"]
            if item.get("id") == "title"
        )
        title["bbox"] = [0.1, 0.1, 0.28, 0.62]
        title["style"]["writingMode"] = "horizontal"
        title["style"]["writingModeSource"] = "vision"
        template = compile_analysis(analysis)
        layer = next(item for item in template["layers"] if item["id"] == title["id"])
        self.assertEqual(layer["style"]["writingMode"], "horizontal")
        self.assertEqual(layer["style"]["writingModeSource"], "vision")

    def test_normalizes_legacy_pixel_bbox(self):
        broken = json.loads(json.dumps(self.analysis))
        broken["observations"][0]["bbox"] = [20, 40, 200, 100]
        template = compile_analysis(broken)
        layer = next(
            item for item in template["layers"]
            if item["id"] == broken["observations"][0]["id"]
        )
        self.assertEqual(layer["bbox"], [0.018519, 0.027778, 0.185185, 0.069444])

    def test_allows_normalized_bbox_with_intentional_edge_bleed(self):
        analysis = json.loads(json.dumps(self.analysis))
        analysis["observations"][0]["bbox"] = [-0.08, 0.1, 0.3, 0.2]
        template = compile_analysis(analysis)
        layer = next(
            item for item in template["layers"]
            if item["id"] == analysis["observations"][0]["id"]
        )
        self.assertEqual(layer["bbox"], [-0.08, 0.1, 0.3, 0.2])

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
        self.assertEqual(title["style"]["fontSize"], 288)
        self.assertEqual(title["style"]["referenceFontSize"], 288)
        self.assertTrue(title["style"]["preserveReferenceFontSize"])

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

    def test_keeps_geometric_pattern_as_a_generated_slot(self):
        analysis = json.loads(json.dumps(self.analysis))
        analysis["observations"].append({
            "id": "geometry",
            "type": "image",
            "role": "geometricPattern",
            "description": "主标题上方的几何装饰",
            "importance": "primary",
            "bbox": [0.08, 0.02, 0.5, 0.12],
            "zIndex": 3,
            "assetId": "reference-pixels",
        })
        template = compile_analysis(analysis)
        geometric = next(
            layer for layer in template["layers"]
            if layer.get("role") == "geometricPattern"
        )
        self.assertEqual(geometric["slot"], "decoration")
        self.assertIsNone(geometric["assetId"])
        self.assertEqual(geometric["importance"], "primary")
        metadata = next(
            item for item in template["decorations"]
            if item["id"] == geometric["id"]
        )
        self.assertEqual(metadata["kind"], "几何图案")
        self.assertEqual(metadata["function"], "版式几何装饰")

    def test_preserves_uploaded_asset_for_generated_image_role(self):
        analysis = json.loads(json.dumps(self.analysis))
        analysis["observations"].append({
            "id": "uploaded-decoration",
            "type": "image",
            "role": "decoration",
            "bbox": [0.7, 0.1, 0.15, 0.15],
            "zIndex": 2,
            "assetId": "/generated/editor_assets/uploaded.png",
        })
        template = compile_analysis(analysis)
        layer = next(
            item for item in template["layers"]
            if item.get("role") == "decoration"
        )
        self.assertEqual(
            layer["assetId"],
            "/generated/editor_assets/uploaded.png",
        )

    def test_color_block_compiles_to_programmatic_shape_without_field(self):
        analysis = json.loads(json.dumps(self.analysis))
        analysis["observations"].append({
            "id": "color-block",
            "type": "image",
            "roleCandidate": "colorBlock",
            "fill": "#416b82",
            "bbox": [0.7, 0.1, 0.2, 0.3],
            "rotation": 12.5,
            "zIndex": 2,
            "opacity": 0.72,
        })
        template = compile_analysis(analysis)
        layer = next(item for item in template["layers"] if item["id"] == "color-block")
        self.assertEqual(layer["type"], "shape")
        self.assertEqual(layer["shape"], "rect")
        self.assertEqual(layer["fill"], "#416b82")
        self.assertEqual(layer["rotation"], 12.5)
        self.assertEqual(layer["opacity"], 0.72)
        self.assertNotIn(
            "color-block",
            {item.get("key") for item in template["fields"]},
        )

    def test_normalizes_lowercase_colorblock_and_generates_logo_field(self):
        template = compile_analysis(self.analysis)
        template["layers"].extend([
            {
                "id": "block",
                "type": "image",
                "role": "colorblock",
                "bbox": [0.62, 0, 0.38, 1],
                "zIndex": 10,
                "opacity": 1,
                "assetId": None,
            },
            {
                "id": "logo",
                "type": "image",
                "role": "logo",
                "bbox": [0.05, 0.9, 0.24, 0.06],
                "zIndex": 3,
                "opacity": 1,
                "assetId": None,
            },
        ])
        normalized = normalize_template(template)
        block = next(layer for layer in normalized["layers"] if layer["id"] == "block")
        logo = next(layer for layer in normalized["layers"] if layer["id"] == "logo")
        self.assertEqual(block["type"], "shape")
        self.assertEqual(block["role"], "colorBlock")
        self.assertEqual(block["shape"], "rect")
        self.assertEqual(logo["type"], "text")
        self.assertEqual(logo["role"], "logo")
        self.assertEqual(logo["bindTo"], "logo")
        self.assertIn("logo", {field["key"] for field in normalized["fields"]})

    def test_color_block_equal_to_background_uses_product_reference_color(self):
        template = compile_analysis(self.analysis)
        template["background"]["color"] = "#f2eadf"
        template["style"]["productColor"] = "#b6282c"
        template["layers"].append({
            "id": "block",
            "type": "shape",
            "role": "colorBlock",
            "bbox": [0.62, 0, 0.38, 1],
            "zIndex": 10,
            "opacity": 1,
            "fill": "#f2eadf",
            "style": {"shape": "rect", "fill": "#f2eadf"},
        })
        normalized = normalize_template(template)
        block = next(layer for layer in normalized["layers"] if layer["id"] == "block")
        self.assertEqual(block["fill"], "#b6282c")

    def test_default_text_is_cleared_for_legacy_and_kept_when_user_edited(self):
        template = compile_analysis(self.analysis)
        title = next(layer for layer in template["layers"] if layer["id"] == "title")
        title["defaultText"] = "旧海报文字"
        normalized = normalize_template(template)
        title = next(layer for layer in normalized["layers"] if layer["id"] == "title")
        self.assertEqual(title["defaultText"], "")

        title["defaultText"] = "用户默认标题"
        title["defaultTextEdited"] = True
        normalized = normalize_template(normalized)
        title = next(layer for layer in normalized["layers"] if layer["id"] == "title")
        self.assertEqual(title["defaultText"], "用户默认标题")


if __name__ == "__main__":
    unittest.main()
