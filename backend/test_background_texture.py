import unittest

import numpy as np

from background_texture import build_textured_background


class BackgroundTextureTests(unittest.TestCase):
    def test_none_is_exactly_solid(self):
        image = build_textured_background((48, 64), "#d8c7a5")
        pixels = np.asarray(image)
        self.assertTrue(np.all(pixels == pixels[0, 0]))
        self.assertEqual(tuple(pixels[0, 0]), (216, 199, 165))

    def test_texture_preserves_average_color_and_adds_variation(self):
        image = build_textured_background(
            (96, 96),
            "#d8c7a5",
            texture="paper",
            intensity=0.2,
            token="sample",
        )
        pixels = np.asarray(image, dtype=np.float32)
        self.assertGreater(float(pixels.std()), 0.5)
        self.assertLess(
            float(np.abs(pixels.mean(axis=(0, 1)) - np.array([216, 199, 165])).max()),
            3.0,
        )

    def test_texture_is_deterministic_for_same_token(self):
        first = build_textured_background(
            (64, 64), "#778899", texture="linen", intensity=0.15, token="a"
        )
        second = build_textured_background(
            (64, 64), "#778899", texture="linen", intensity=0.15, token="a"
        )
        third = build_textured_background(
            (64, 64), "#778899", texture="linen", intensity=0.15, token="b"
        )
        self.assertTrue(np.array_equal(np.asarray(first), np.asarray(second)))
        self.assertFalse(np.array_equal(np.asarray(first), np.asarray(third)))


if __name__ == "__main__":
    unittest.main()
