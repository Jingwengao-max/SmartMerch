import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from layer_priority import LAYER_PRIORITY_VERSION, apply_layer_priority
from poster_analyzer import analyze_reference
from template_compiler import compile_analysis


ROOT = Path(__file__).resolve().parent


def observation(layer_id, role, element_type="image", z_index=1):
    return {
        "id": layer_id,
        "type": element_type,
        "roleCandidate": role,
        "bbox": [0.1, 0.1, 0.3, 0.2],
        "zIndex": z_index,
        "opacity": 1,
    }


class LayerPriorityTests(unittest.TestCase):
    def test_orders_text_product_decoration_then_geometry(self):
        layers = [
            observation("geo", "geometricPattern", z_index=100),
            observation("block", "colorBlock", "shape", z_index=90),
            observation("deco", "decoration", z_index=80),
            observation("product", "product", z_index=70),
            observation("caption", "footer", "text", z_index=2),
            observation("title", "title", "text", z_index=1),
        ]
        ordered = apply_layer_priority(layers)
        self.assertEqual(
            [item["id"] for item in ordered],
            ["caption", "title", "product", "deco", "geo", "block"],
        )
        self.assertEqual([item["zIndex"] for item in ordered], [6, 5, 4, 3, 2, 1])

    def test_analyzer_overrides_model_z_order_and_marks_priority_applied(self):
        raw = {
            "style": {
                "adjectives": ["简洁", "现代", "克制", "清晰", "平衡"],
                "palette": ["#f5f2eb", "#cbd5e1", "#334155"],
            },
            "background": {"color": "#f5f2eb"},
            "decorations": [
                {"id": "deco", "function": "点缀", "kind": "真实物品"},
            ],
            "observations": [
                observation("geo", "geometricPattern", z_index=50)
                | {"bbox": {"left": 0.05, "top": 0.05, "right": 0.3, "bottom": 0.2}},
                observation("deco", "decoration", z_index=40)
                | {"bbox": {"left": 0.6, "top": 0.6, "right": 0.8, "bottom": 0.8}},
                observation("product", "product", z_index=30)
                | {"bbox": {"left": 0.25, "top": 0.25, "right": 0.7, "bottom": 0.8}},
                observation("title", "title", "text", z_index=1)
                | {
                    "text": "标题",
                    "bbox": {"left": 0.1, "top": 0.05, "right": 0.9, "bottom": 0.2},
                },
            ],
        }
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "poster.png"
            Image.new("RGB", (160, 200), (245, 242, 235)).save(source)
            with patch("poster_analyzer.ai_configured", return_value=True), \
                    patch("poster_analyzer._call_vision", return_value=raw):
                analysis = analyze_reference(source)
        self.assertEqual(
            [item["roleCandidate"] for item in analysis["observations"]],
            ["title", "product", "decoration", "geometricPattern"],
        )
        self.assertEqual(
            [item["zIndex"] for item in analysis["observations"]],
            [4, 3, 2, 1],
        )
        self.assertEqual(
            analysis["analysisMeta"]["layerPriorityVersion"],
            LAYER_PRIORITY_VERSION,
        )
        self.assertFalse(analysis["analysisMeta"]["layerOrderCustomized"])

    def test_compiler_applies_priority_until_user_customizes_order(self):
        analysis = json.loads(
            (ROOT / "training" / "template_analysis_sample.json").read_text(
                encoding="utf-8"
            )
        )
        analysis["observations"] = [
            observation("geo", "geometricPattern", z_index=20),
            observation("product", "product", z_index=10),
            observation("title", "title", "text", z_index=1),
        ]
        analysis["analysisMeta"] = {
            "layerPriorityVersion": LAYER_PRIORITY_VERSION,
            "layerOrderCustomized": False,
        }
        template = compile_analysis(analysis)
        self.assertEqual(
            [layer["role"] for layer in template["layers"]],
            ["title", "product", "geometricPattern"],
        )
        self.assertEqual([layer["zIndex"] for layer in template["layers"]], [3, 2, 1])

        analysis["observations"].sort(key=lambda item: item["id"] != "geo")
        analysis["observations"][0]["zIndex"] = 30
        analysis["analysisMeta"]["layerOrderCustomized"] = True
        custom = compile_analysis(analysis)
        self.assertEqual(
            [layer["role"] for layer in custom["layers"]],
            ["geometricPattern", "product", "title"],
        )
        self.assertEqual([layer["zIndex"] for layer in custom["layers"]], [30, 10, 1])


if __name__ == "__main__":
    unittest.main()
