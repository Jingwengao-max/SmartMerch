import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from collage_poster import CANVAS, compile_recipe, evaluate, generate_assets, layered_elements
from style_specs import STYLE_SPECS


class CollagePosterTests(unittest.TestCase):
    def _product(self) -> Image.Image:
        image = Image.new("RGBA", (360, 700), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((70, 20, 290, 680), 70, fill=(204, 54, 42, 255))
        draw.rectangle((105, 230, 255, 470), fill=(244, 198, 132, 255))
        return image

    def test_recipe_has_limited_ink_collage_contract(self):
        recipe = compile_recipe({"title": "冬日山楂", "facts": ["晶莹糖壳", "酸甜果肉", "现做现吃"]}, (210, 50, 35))
        self.assertEqual(recipe["printBoolean"], "overprint")
        self.assertIn("torn-paper", recipe["mechanism"])
        self.assertIn("untouched product", recipe["mechanism"])
        self.assertEqual(recipe["title"], "冬日山楂")
        self.assertEqual(len(recipe["facts"]), 3)

    def test_copy_form_lists_main_title_before_subtitle(self):
        keys = [field["key"] for field in STYLE_SPECS["collage"]["fields"]]
        self.assertEqual(keys[:2], ["title", "subtitle"])

    def test_assets_are_local_and_product_is_not_rewritten(self):
        with tempfile.TemporaryDirectory() as directory:
            result = generate_assets(Path(directory), self._product(), {"title": "冬日山楂"}, (210, 50, 35))
            with Image.open(result["paperPath"]) as paper:
                self.assertEqual(paper.size, CANVAS)
            with Image.open(result["tornPath"]) as torn:
                self.assertEqual(torn.mode, "RGBA")
                self.assertLess(torn.getchannel("A").getextrema()[0], 255)
            self.assertEqual(result["productSize"], self._product().size)
            self.assertNotIn("productPath", result)

    def test_document_keeps_collage_parts_editable(self):
        recipe = compile_recipe({"title": "冬日山楂"}, (210, 50, 35))
        elements = layered_elements("/paper.jpg", "/torn.png", "/product.png", (360, 700), recipe)
        by_id = {element["id"]: element for element in elements}
        self.assertEqual(len(elements), 11)
        self.assertEqual(by_id["collage-torn-sheet"]["role"], "torn-paper")
        self.assertEqual(by_id["collage-product"]["role"], "product")
        self.assertEqual(by_id["collage-title"]["type"], "text")
        self.assertTrue(evaluate(recipe, elements)["passed"])


if __name__ == "__main__":
    unittest.main()
