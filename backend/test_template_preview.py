import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import api as api_module
from services.rendering import PosterRenderer
from services.template_preview import render_template_preview
from template_compiler import compile_analysis
from template_store import save_template


ROOT = Path(__file__).resolve().parent


class TemplatePreviewTests(unittest.TestCase):
    def setUp(self):
        analysis = json.loads(
            (ROOT / "training" / "template_analysis_sample.json").read_text(
                encoding="utf-8"
            )
        )
        self.template = compile_analysis(
            analysis,
            "preview_sample",
            "预览模板",
        )

    @staticmethod
    def renderer(generated: Path) -> PosterRenderer:
        root = generated.parent
        return PosterRenderer(
            generated_dir=generated,
            works_dir=root / "works",
            decoration_dir=root / "decorations",
            poster_design_dir=root / "poster-design",
        )

    def test_render_template_preview_is_small_nonempty_portrait(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            preview = render_template_preview(
                self.template,
                self.renderer(root / "generated"),
            )
            expected_width = round(480 * self.template["canvas"]["width"] / self.template["canvas"]["height"])
            self.assertEqual(preview.mode, "RGB")
            self.assertEqual(preview.size, (expected_width, 480))
            self.assertLessEqual(preview.width, 360)
            colors = preview.resize((48, 64)).getcolors(maxcolors=48 * 64)
            self.assertGreater(len(colors), 12)

    def test_template_list_backfills_each_missing_preview(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            generated = root / "generated"
            templates_dir = generated / "templates"
            saved = save_template(self.template, templates_dir)
            renderer = self.renderer(generated)
            with (
                patch.object(api_module, "GENERATED_DIR", generated),
                patch.object(api_module, "DYNAMIC_TEMPLATE_DIR", templates_dir),
                patch.object(api_module, "BUILTIN_TEMPLATE_DIR", root / "no-builtins"),
                patch.object(api_module, "_poster_renderer", renderer),
            ):
                summaries = api_module.dynamic_templates()["templates"]
            self.assertEqual(len(summaries), 1)
            preview_url = summaries[0]["previewUrl"]
            self.assertTrue(
                preview_url.startswith(
                    f"/api/templates/{saved['templateId']}/preview?v="
                )
            )
            preview_path = templates_dir / saved["templateId"] / "preview.jpg"
            self.assertTrue(preview_path.is_file())
            with Image.open(preview_path) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertLessEqual(max(image.size), 480)
            with (
                patch.object(api_module, "DYNAMIC_TEMPLATE_DIR", templates_dir),
                patch.object(api_module, "_poster_renderer", renderer),
            ):
                response = api_module.dynamic_template_preview(saved["templateId"])
            self.assertEqual(response.media_type, "image/jpeg")
            self.assertTrue(Path(response.path).is_file())

    def test_save_and_update_refresh_the_preview(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            generated = root / "generated"
            templates_dir = generated / "templates"
            renderer = self.renderer(generated)
            template = deepcopy(self.template)
            template["templateId"] = "preview_saved"
            template["background"]["color"] = "#123456"
            with (
                patch.object(api_module, "GENERATED_DIR", generated),
                patch.object(api_module, "DYNAMIC_TEMPLATE_DIR", templates_dir),
                patch.object(api_module, "_poster_renderer", renderer),
            ):
                api_module.save_poster_template({"template": template})
                preview_path = templates_dir / "preview_saved" / "preview.jpg"
                first_preview = preview_path.read_bytes()
                template["background"]["color"] = "#fff7d6"
                api_module.update_poster_template(
                    "preview_saved",
                    {"template": template},
                )
                updated_preview = preview_path.read_bytes()
            self.assertNotEqual(first_preview, updated_preview)


if __name__ == "__main__":
    unittest.main()
