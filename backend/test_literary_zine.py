import base64
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from literary_zine import CANVAS, compile_recipe, evaluate, generate, layered_elements, typography_elements


def _generated_payload() -> str:
    image = Image.new("RGB", (1024, 1536), "#f1eadb")
    draw = ImageDraw.Draw(image)
    draw.rectangle((390, 520, 650, 1040), fill="#777777")
    draw.rectangle((430, 650, 610, 800), fill="#2452c6")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


class LiteraryZineTests(unittest.TestCase):
    def test_recipe_compiler_is_deterministic(self):
        copy = {"theme": "雨后玻璃瓶", "phrase": "AFTER RAIN", "note": "瓶身上留着一点水汽"}
        first = compile_recipe(copy, (80, 120, 170))
        second = compile_recipe(copy, (80, 120, 170))
        self.assertEqual(first, second)
        self.assertEqual(first["theme"], "雨后玻璃瓶")
        self.assertIn(first["texture"], ("xerox softness", "risograph grain", "letterpress ink bleed", "halftone degradation", "scan noise and paper fibers", "slight misregistration"))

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

    def test_long_title_is_wrapped_without_clipping_or_covering_note(self):
        recipe = compile_recipe(
            {
                "theme": "冬日山楂",
                "phrase": "糖壳薄如初雪，咬开是瞬间藏甜的小时候。",
                "note": "糖衣在光下泛着温润光泽，边缘微翘。",
            },
            (210, 52, 30),
        )
        elements = typography_elements(recipe)
        by_id = {element["id"]: element for element in elements}
        title = by_id["literary-phrase"]
        note = by_id["literary-note"]
        lines = title["content"].splitlines()
        self.assertTrue(all(len(line) <= 9 for line in lines))
        self.assertLessEqual(len(lines) * title["lineHeight"], title["height"])
        if title["y"] > 1000:
            self.assertLessEqual(title["y"] + title["height"], note["y"])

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

    def test_generation_writes_deterministic_local_paper_without_api(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "literary.jpg"
            second = Path(directory) / "literary-second.jpg"
            result = generate(target, {"theme": "日常瓶子", "phrase": "STILL HERE"}, (120, 90, 60))
            generate(second, {"theme": "日常瓶子", "phrase": "STILL HERE"}, (120, 90, 60))
            self.assertTrue(target.is_file())
            with Image.open(target) as generated:
                self.assertEqual(generated.size, CANVAS)
                self.assertTrue(evaluate(generated, require_accent=False)["passed"])
            self.assertIn("recipe", result)
            self.assertEqual(target.read_bytes(), second.read_bytes())


if __name__ == "__main__":
    unittest.main()
