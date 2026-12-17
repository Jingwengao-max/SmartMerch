import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from cutout_refinement import (
    alpha_profile,
    harden_alpha,
    matting_mode,
    needs_alpha_refinement,
    refine_cutout_with_masks,
    refine_cutout_with_model_masks,
    save_cutout_variants,
    soften_alpha_edges,
    smooth_binary_alpha,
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

    def test_final_alpha_is_strictly_binary(self):
        image = Image.new("RGBA", (4, 1), (0, 0, 0, 0))
        pixels = image.load()
        pixels[0, 0] = (10, 20, 30, 0)
        pixels[1, 0] = (10, 20, 30, 1)
        pixels[2, 0] = (10, 20, 30, 150)
        pixels[3, 0] = (10, 20, 30, 255)

        result = harden_alpha(image)

        self.assertEqual(
            [result.getpixel((x, 0))[3] for x in range(4)],
            [0, 255, 255, 255],
        )

    def test_smoothing_rounds_edges_and_closes_tiny_pinholes(self):
        image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle((20, 20, 79, 79), fill=(120, 80, 70, 255))
        draw.rectangle((48, 48, 51, 51), fill=(0, 0, 0, 0))
        draw.line((49, 12, 50, 19), fill=(120, 80, 70, 255), width=1)

        result = smooth_binary_alpha(image, 2.0)

        values = {
            value
            for _, value in result.getchannel("A").getcolors(maxcolors=10000)
        }
        self.assertEqual(values, {0, 255})
        self.assertEqual(result.getpixel((49, 49))[3], 255)
        self.assertEqual(result.getpixel((49, 14))[3], 0)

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

    def test_local_masks_edit_current_cutout_without_reidentifying(self):
        source = Image.new("RGBA", (100, 100), (180, 90, 70, 255))
        automatic = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        ImageDraw.Draw(automatic).rectangle(
            (50, 0, 99, 99),
            fill=(30, 110, 190, 255),
        )
        keep = Image.new("L", (100, 100), 0)
        erase = Image.new("L", (100, 100), 0)
        ImageDraw.Draw(keep).rectangle((0, 0, 49, 99), fill=255)
        ImageDraw.Draw(erase).rectangle((70, 40, 80, 60), fill=255)

        refined = refine_cutout_with_masks(
            source,
            automatic,
            keep,
            erase,
            feather_radius=0,
        )

        self.assertEqual(refined.getpixel((25, 50)), (180, 90, 70, 255))
        self.assertEqual(refined.getpixel((55, 50)), (30, 110, 190, 255))
        self.assertEqual(refined.getpixel((75, 50))[3], 0)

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
