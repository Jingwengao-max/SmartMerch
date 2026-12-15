import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from cutout_refinement import (
    alpha_profile,
    matting_mode,
    needs_alpha_refinement,
    refine_cutout_with_masks,
    refine_cutout_with_model_masks,
    save_cutout_variants,
    soften_alpha_edges,
    smooth_foreground_boundary,
    solidify_foreground_interior,
)


class CutoutRefinementTests(unittest.TestCase):
    def _binary_cutout(self):
        image = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        ImageDraw.Draw(image).ellipse(
            (30, 30, 169, 169),
            fill=(100, 80, 70, 255),
        )
        return image

    def test_matting_mode_parses_auto_and_explicit_values(self):
        with patch.dict(os.environ, {"TEST_MATTING": "auto"}, clear=False):
            self.assertEqual(matting_mode("TEST_MATTING"), "auto")
        with patch.dict(os.environ, {"TEST_MATTING": "1"}, clear=False):
            self.assertEqual(matting_mode("TEST_MATTING"), "always")
        with patch.dict(os.environ, {"TEST_MATTING": "off"}, clear=False):
            self.assertEqual(matting_mode("TEST_MATTING"), "off")

    def test_binary_mask_needs_matting_but_softened_mask_does_not(self):
        binary = self._binary_cutout()
        needs, binary_profile = needs_alpha_refinement(binary)
        self.assertTrue(needs)
        self.assertEqual(binary_profile["partialRatio"], 0)

        softened = soften_alpha_edges(binary)
        needs, soft_profile = needs_alpha_refinement(softened)
        self.assertFalse(needs)
        self.assertGreater(soft_profile["partialRatio"], 0)
        self.assertLess(soft_profile["visibleBorderRatio"], 0.35)

    def test_alpha_profile_reports_visible_ratio_and_border(self):
        profile = alpha_profile(self._binary_cutout())
        self.assertGreater(profile["visiblePixels"], 0)
        self.assertIn("visibleBorderRatio", profile)

    def test_boundary_smoothing_rounds_small_jagged_protrusions(self):
        image = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle((20, 20, 59, 59), fill=(120, 80, 70, 255))
        draw.rectangle((39, 12, 40, 19), fill=(120, 80, 70, 255))

        result = smooth_foreground_boundary(image, 2.0)

        self.assertEqual(result.getpixel((40, 40))[3], 255)
        self.assertLess(result.getpixel((39, 13))[3], 255)
        self.assertLess(result.getpixel((20, 20))[3], 255)

    def test_interior_alpha_becomes_fully_opaque_while_outer_edge_stays_soft(self):
        image = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((20, 20, 179, 179), fill=(110, 80, 70, 180))
        draw.ellipse((55, 55, 134, 134), fill=(0, 0, 0, 0))
        source = Image.new("RGBA", image.size, (200, 60, 40, 255))

        result = solidify_foreground_interior(image, source)

        self.assertEqual(result.getpixel((100, 100))[3], 0)
        self.assertEqual(result.getpixel((40, 100))[3], 255)
        self.assertEqual(result.getpixel((40, 100))[:3], (200, 60, 40))
        self.assertEqual(result.getpixel((0, 0))[3], 0)
        self.assertLess(result.getpixel((100, 20))[3], 255)

    def test_only_small_enclosed_holes_are_repaired(self):
        image = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((20, 20, 279, 279), fill=(110, 80, 70, 150))
        draw.rectangle((140, 80, 146, 86), fill=(0, 0, 0, 0))
        draw.rectangle((100, 110, 199, 209), fill=(0, 0, 0, 0))
        source = Image.new("RGBA", image.size, (200, 60, 40, 255))

        result = solidify_foreground_interior(image, source)

        self.assertEqual(result.getpixel((143, 83))[3], 255)
        self.assertEqual(result.getpixel((150, 160))[3], 0)
        self.assertEqual(result.getpixel((50, 150))[3], 255)

    def test_manual_keep_brush_recovers_missing_translucent_area(self):
        source = Image.new("RGBA", (100, 100), (180, 90, 70, 150))
        automatic = Image.new("RGBA", (100, 100), (180, 90, 70, 0))
        automatic.putalpha(Image.new("L", (100, 100), 0))
        keep = Image.new("L", (100, 100), 0)
        ImageDraw.Draw(keep).rectangle((50, 0, 99, 99), fill=255)
        erase = Image.new("L", (100, 100), 0)
        calls = []

        def segment(image):
            calls.append(image.size)
            guided = Image.new("RGBA", image.size, (180, 90, 70, 150))
            return guided

        refined = refine_cutout_with_model_masks(
            source,
            automatic,
            keep,
            erase,
            segment,
            feather_radius=0,
        )
        self.assertEqual(refined.getpixel((75, 50))[3], 255)
        self.assertEqual(refined.getpixel((25, 50))[3], 0)
        self.assertEqual(len(calls), 1)
        self.assertNotEqual(calls[0], source.size)

    def test_manual_erase_brush_removes_residual_area(self):
        source = Image.new("RGBA", (100, 100), (180, 90, 70, 255))
        automatic = source.copy()
        keep = Image.new("L", (100, 100), 0)
        erase = Image.new("L", (100, 100), 0)
        ImageDraw.Draw(erase).rectangle((40, 40, 60, 60), fill=255)

        def segment(image):
            return image.copy()

        refined = refine_cutout_with_model_masks(
            source,
            automatic,
            keep,
            erase,
            segment,
            feather_radius=0,
        )
        self.assertEqual(refined.getpixel((50, 50))[3], 0)
        self.assertEqual(refined.getpixel((10, 10))[3], 255)

    def test_save_cutout_variants_keeps_editor_coordinates(self):
        image = Image.new("RGBA", (120, 100), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle((30, 20, 79, 69), fill=(90, 120, 150, 255))
        with tempfile.TemporaryDirectory() as temporary:
            full = Path(temporary) / "full.png"
            cropped = Path(temporary) / "cropped.png"
            result = save_cutout_variants(image, full, cropped)
            with Image.open(full) as opened_full, Image.open(cropped) as opened_cropped:
                self.assertEqual(opened_full.size, (120, 100))
                self.assertEqual(opened_cropped.size, (50, 50))
                self.assertEqual(opened_full.getpixel((30, 20))[3], 255)
            self.assertEqual(result.size, (50, 50))


if __name__ == "__main__":
    unittest.main()
