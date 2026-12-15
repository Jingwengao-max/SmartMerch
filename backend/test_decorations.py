import unittest

from decoration_catalog import (
    append_decoration,
    fit_rect_in_slot,
    imported_decorations,
)


class DecorationCatalogTests(unittest.TestCase):
    def test_imported_photo_library_metadata_is_valid(self):
        items = imported_decorations()
        self.assertGreaterEqual(len(items), 50)
        categories = {item["category"] for item in items}
        self.assertTrue({"节庆", "食品", "饮品", "购物", "数码", "家居"} <= categories)
        self.assertTrue({"item", "decoration"} <= {item["kind"] for item in items})
        self.assertTrue(all(item["processing"] == "rembg-u2netp" for item in items))
        self.assertTrue(all(item["license"] in {"CC0", "PDM"} for item in items))
        self.assertTrue(all(
            item["src"].startswith("/decorations/real/") for item in items
        ))

    def test_fit_rect_preserves_asset_aspect_ratio(self):
        rect = fit_rect_in_slot(
            {"x": 100, "y": 50, "width": 200, "height": 100},
            (400, 200),
        )
        self.assertEqual(rect, (100, 50, 200, 100))
        rect = fit_rect_in_slot(
            {"x": 100, "y": 50, "width": 200, "height": 300},
            (400, 200),
        )
        self.assertEqual(rect, (100, 150, 200, 100))

    def test_append_decoration_preserves_geometric_pattern_role(self):
        document = {"elements": []}
        element = append_decoration(
            document,
            {
                "slotId": "geometry",
                "role": "geometricPattern",
                "x": 10,
                "y": 20,
                "width": 200,
                "height": 100,
            },
            {"src": "/generated/geometry.png", "width": 400, "height": 200},
            "decoration-geometry-1",
            "generated",
        )
        self.assertEqual(element["role"], "geometricPattern")
        self.assertEqual(document["elements"][0]["role"], "geometricPattern")


if __name__ == "__main__":
    unittest.main()
