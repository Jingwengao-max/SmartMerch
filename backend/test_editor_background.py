import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from PIL import Image
from starlette.requests import Request
from starlette.responses import Response

import api


class EditorBackgroundTests(unittest.TestCase):
    @staticmethod
    def request() -> Request:
        return Request({"type": "http", "headers": []})

    def test_generates_only_a_new_background_asset(self):
        with tempfile.TemporaryDirectory() as temporary:
            generated = Path(temporary)
            with patch.object(api, "GENERATED_DIR", generated):
                result = api.render_editor_background(
                    {
                        "width": 320,
                        "height": 480,
                        "color": "#f5f0e6",
                        "texture": "linen",
                        "intensity": 0.12,
                        "scale": 1.2,
                        "token": "editor-test",
                    },
                    self.request(),
                    Response(),
                )
            relative = result["url"].removeprefix("/generated/")
            target = generated / relative
            self.assertTrue(target.is_file())
            with Image.open(target) as image:
                self.assertEqual(image.size, (320, 480))
                self.assertEqual(image.mode, "RGB")

    def test_rejects_invalid_background_settings(self):
        with self.assertRaises(HTTPException):
            api.render_editor_background(
                {
                    "width": 320,
                    "height": 480,
                    "color": "red",
                    "texture": "paper",
                },
                self.request(),
                Response(),
            )


if __name__ == "__main__":
    unittest.main()
