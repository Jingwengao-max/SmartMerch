import io
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi import BackgroundTasks, Request, Response, UploadFile
from PIL import Image, ImageDraw

import main
from routers.cutout import create_cutout_router


class CutoutPerformanceTests(unittest.TestCase):
    def test_concurrent_fallback_is_loaded_once_and_configuration_changes_are_honored(self):
        attempts = []

        def load(name):
            attempts.append(name)
            time.sleep(0.01)
            if name == "isnet-general-use":
                raise OSError("missing")
            return object()

        with patch.multiple(main, _REMBG_SESSION=None, _REMBG_MODEL="", _REMBG_REQUESTED=""), \
                patch.dict(os.environ, PRODUCT_CUTOUT_MODEL="isnet-general-use"):
            with ThreadPoolExecutor(max_workers=5) as pool:
                sessions = list(pool.map(main._product_session, [load] * 5))
            self.assertTrue(all(item is sessions[0] for item in sessions))
            self.assertIs(main._product_session(load), sessions[0])
            self.assertEqual(attempts, ["isnet-general-use", "u2net"])
            os.environ["PRODUCT_CUTOUT_MODEL"] = "another"
            self.assertIsNot(main._product_session(load), sessions[0])
            self.assertEqual(attempts[-1], "another")

    def test_keying_matches_single_row_across_tile_boundaries(self):
        row = Image.new("RGBA", (1024, 1))
        row.putdata([(255 - x % 24, 255, 255, (x * 17) % 256) for x in range(1024)])
        image = row.resize((1024, 515), Image.Resampling.NEAREST)
        keyed, count = main._remove_uniform_background(image, (255, 255, 255))
        expected, per_row = main._remove_uniform_background(row, (255, 255, 255))
        self.assertEqual(keyed.tobytes(), expected.tobytes() * image.height)
        self.assertEqual(count, per_row * image.height)
        self.assertEqual(keyed.getpixel((15, 256)), (233, 255, 255, 175))

    def test_low_contrast_key_falls_back_to_segmentation(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "white.png"
            image = Image.new("RGB", (128, 128), "white")
            ImageDraw.Draw(image).ellipse((20, 20, 100, 100), fill=(250, 250, 250))
            image.save(source)
            with patch.object(main, "_run_rembg", return_value=image.convert("RGBA")) as model:
                main.cutout(source, Path(tmp) / "result.png")
            model.assert_called_once()

    def test_route_times_stages_and_defers_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            router = create_cutout_router(Path(tmp), str)
            upload = next(route.endpoint for route in router.routes if route.path == "/api/cutout")
            data = io.BytesIO()
            image = Image.new("RGB", (256, 200), "white")
            ImageDraw.Draw(image).ellipse((40, 50, 150, 140), fill="blue")
            image.save(data, format="PNG")
            data.seek(0)
            response = Response()
            tasks = BackgroundTasks()
            result = upload(Request({"type": "http", "headers": []}), response, tasks,
                            UploadFile(data, filename="test.png"))
            for stage in ("store", "decode", "detect", "key", "editor_png", "output_png", "features"):
                self.assertIn(stage + ";dur=", response.headers["server-timing"])
            self.assertEqual(len(tasks.tasks), 1)
            with Image.open(result["editorCutoutUrl"]) as full:
                self.assertEqual(full.size, image.size)
            with Image.open(result["cutoutUrl"]) as cropped:
                self.assertEqual(cropped.size, (111, 91))
