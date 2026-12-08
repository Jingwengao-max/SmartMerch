import unittest

from text_box import fit_text_to_box, text_box_report


class TextBoxTests(unittest.TestCase):
    def test_fit_reduces_font_until_text_fits_its_own_box(self):
        element = {
            "type": "text",
            "content": "智能桌面摄像设备",
            "fontSize": 120,
            "fontWeight": 700,
            "fontFamily": "sans",
            "lineHeight": 140,
            "letterSpacing": 4,
            "x": 0,
            "y": 0,
            "width": 180,
            "height": 90,
        }
        before = text_box_report(element)
        self.assertFalse(before["fits"])
        after = fit_text_to_box(element)
        self.assertTrue(after["fits"])
        self.assertLess(element["fontSize"], 120)
        self.assertTrue(element["textFit"]["fits"])

    def test_already_fitting_text_is_not_changed(self):
        element = {
            "type": "text",
            "content": "新品",
            "fontSize": 48,
            "fontWeight": 700,
            "fontFamily": "sans",
            "lineHeight": 56,
            "x": 0,
            "y": 0,
            "width": 240,
            "height": 100,
        }
        fit_text_to_box(element)
        self.assertEqual(element["fontSize"], 48)
        self.assertTrue(element["textFit"]["fits"])

    def test_uses_actual_glyph_bounds_instead_of_sample_text_height(self):
        element = {
            "type": "text",
            "content": "春意绽放",
            "fontSize": 195,
            "fontWeight": 700,
            "fontFamily": "sans",
            "lineHeight": 230,
            "x": 0,
            "y": 0,
            "width": 787,
            "height": 206,
        }
        report = text_box_report(element)
        self.assertTrue(report["fits"])
        self.assertLess(report["height"], 206)
        self.assertLess(report["width"], 787)

    def test_vertical_writing_measures_columns_instead_of_horizontal_width(self):
        element = {
            "type": "text",
            "content": "上下左右",
            "fontSize": 80,
            "fontWeight": 700,
            "fontFamily": "sans",
            "lineHeight": 96,
            "writingMode": "vertical",
            "preserveReferenceFontSize": True,
            "x": 0,
            "y": 0,
            "width": 140,
            "height": 500,
        }
        report = text_box_report(element)
        self.assertTrue(report["fits"])
        self.assertLess(report["width"], 140)
        self.assertGreater(report["height"], 200)


if __name__ == "__main__":
    unittest.main()
