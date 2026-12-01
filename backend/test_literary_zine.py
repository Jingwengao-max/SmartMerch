import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from literary_zine import CANVAS, compile_prompt, compile_recipe, evaluate, generate, layered_elements, typography_elements


def _generated_payload() -> str:
    image = Image.new("RGB", (1024, 1536), "#f1eadb")
    draw = ImageDraw.Draw(image)
    draw.rectangle((390, 520, 650, 1040), fill="#777777")
    draw.rectangle((430, 650, 610, 800), fill="#2452c6")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


class LiteraryZineTests(unittest.TestCase):
    def test_compiler_is_deterministic_and_has_four_paragraphs(self):
        copy = {"theme": "雨后玻璃瓶", "phrase": "AFTER RAIN", "note": "瓶身上留着一点水汽"}
        first = compile_recipe(copy, (80, 120, 170))
        second = compile_recipe(copy, (80, 120, 170))
        self.assertEqual(first, second)
        prompt = compile_prompt(first)
        self.assertEqual(len(prompt.split("\n\n")), 4)
        self.assertIn("3:5", prompt)
        self.assertIn("calm and open", prompt)
        self.assertIn("empty paper field", prompt)
        self.assertIn("render no letters", prompt.lower())
        self.assertIn("no product", prompt.lower())

    def test_exact_copy_is_added_as_editable_local_text_layers(self):
        recipe = compile_recipe(
            {"theme": "雨后玻璃瓶", "phrase": "AFTER RAIN", "note": "瓶身上留着一点水汽"},
            (80, 120, 170),
        )
        elements = typography_elements(recipe)
        self.assertEqual(len(elements), 4)
        self.assertTrue(all(element["type"] == "text" for element in elements))
        self.assertEqual(elements[0]["content"], "AFTER RAIN")
        self.assertEqual(elements[2]["content"], "瓶身上留着一点水汽")
        self.assertTrue(all(element["zIndex"] > 0 for element in elements))

    def test_full_layer_stack_keeps_background_product_decor_and_copy_separate(self):
        recipe = compile_recipe(
            {"theme": "雨后玻璃瓶", "phrase": "AFTER RAIN", "note": "瓶身上留着一点水汽"},
            (80, 120, 170),
        )
        elements = layered_elements("/generated/paper.jpg", "/generated/product.png", (300, 700), recipe)
        by_id = {element["id"]: element for element in elements}
        self.assertEqual(by_id["literary-paper"]["role"], "background")
        self.assertEqual(by_id["literary-product"]["role"], "product")
        self.assertEqual(by_id["literary-accent-block"]["type"], "shape")
        self.assertEqual(by_id["literary-phrase"]["type"], "text")
        self.assertEqual(len(elements), 9)

    def test_quality_gate_accepts_sparse_paper_poster(self):
        image = Image.open(io.BytesIO(base64.b64decode(_generated_payload()))).resize(CANVAS)
        quality = evaluate(image)
        self.assertTrue(quality["checks"]["ratio3x5"])
        self.assertTrue(quality["checks"]["openPaper"])
        self.assertTrue(quality["checks"]["visibleAccent"])

    def test_generation_calls_image_edit_api_and_writes_single_image(self):
        response = Mock(ok=True)
        response.json.return_value = {"data": [{"b64_json": _generated_payload()}]}
        product = Image.new("RGBA", (120, 240), (120, 90, 60, 255))
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "product.png"
            target = Path(directory) / "literary.jpg"
            product.save(source)
            with patch.dict("os.environ", {
                "IMAGE_API_URL": "https://example.test/v1",
                "IMAGE_API_KEY": "secret",
                "IMAGE_MODEL": "image-model",
            }, clear=True), patch("literary_zine.requests.post", return_value=response) as post:
                result = generate(target, {"theme": "日常瓶子", "phrase": "STILL HERE"}, (120, 90, 60))
            self.assertTrue(target.is_file())
            with Image.open(target) as generated:
                self.assertEqual(generated.size, CANVAS)
            self.assertIn("recipe", result)
            self.assertLessEqual(post.call_count, 2)
            self.assertEqual(post.call_args.args[0], "https://example.test/v1/images/generations")
            self.assertEqual(post.call_args.kwargs["json"]["model"], "image-model")
            self.assertNotIn("files", post.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
