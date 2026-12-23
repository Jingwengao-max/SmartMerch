import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Request, Response, UploadFile
from PIL import Image

import api
import generation_jobs as jobs
from services import product_image


class GenerationLifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "job.json"

    def test_reader_reloads_foreign_progress_without_renewing_stale_jobs(self):
        for status in ("queued", "running"):
            self.path.write_text(json.dumps({"status": status}))
            self.assertEqual(jobs.get("foreign", persist_path=self.path)["status"], status)
            os.utime(self.path, (1, 1))
            self.assertEqual(jobs.get("foreign", persist_path=self.path)["status"], "failed")
            self.assertEqual(json.loads(self.path.read_text())["status"], status)
        self.path.write_text('{"status": "completed"}')
        self.assertEqual(jobs.get("foreign", persist_path=self.path)["status"], "completed")
        self.assertNotIn("foreign", jobs._JOBS)

    def test_eviction_keeps_active_jobs_and_persisted_results(self):
        with patch.object(jobs, "_CACHE_LIMIT", 1):
            jobs.create("active")
            jobs.create("first", persist_path=self.path)
            jobs.complete("first", {"image": "saved"})
            jobs.create("second")
            jobs.fail("second", "failed")
            self.assertNotIn("first", jobs._JOBS)
            self.assertNotIn("first", jobs._PERSIST_PATHS)
            self.assertEqual(jobs.get("first", persist_path=self.path)["result"]["image"], "saved")
            self.assertEqual(jobs.get("active")["status"], "queued")
            with patch.object(jobs, "_CACHE_SECONDS", 0):
                self.assertIsNone(jobs.get("second"))
            jobs.complete("active", {})

    def test_reuses_automatic_manual_and_original_uploads(self):
        job_id = "0123456789ab"
        folder = self.root / job_id
        folder.mkdir()
        source = self.root / "source.png"
        target = self.root / "result.png"
        for name, color in (("source.png", "red"), ("product_cutout.png", "green"),
                            ("product_cutout_manual.png", "blue")):
            Image.new("RGB", (3, 3), color).save(folder / name)
        with patch.object(product_image, "cutout") as cutout:
            for name, expected in (("source.png", "green"), ("product_cutout.png", "green"),
                                   ("product_cutout_manual.png", "blue")):
                source.write_bytes((folder / name).read_bytes())
                result = product_image.prepare_product(source, target, self.root, job_id)
                self.assertEqual(result.getpixel((0, 0)), Image.new("RGBA", (1, 1), expected).getpixel((0, 0)))
            cutout.assert_not_called()
            source.write_bytes(b"different")
            product_image.prepare_product(source, target, self.root, job_id)
            cutout.assert_called_once_with(source, target)

    def test_admission_rejects_overflow_and_releases_on_errors(self):
        gate = threading.BoundedSemaphore(1)
        request = Request({"type": "http", "headers": []})
        image = UploadFile(io.BytesIO(b"sample"), filename="test.png")
        args = (request, Response(), "template", image, "{}", "")
        with patch.object(api, "generation_admission", gate), patch.object(
            api, "_load_any_template", return_value={}
        ), patch.object(api, "GENERATED_DIR", self.root):
            gate.acquire()
            with self.assertRaises(HTTPException) as busy:
                api.generate_from_dynamic_template_async(*args)
            self.assertEqual(busy.exception.status_code, 503)
            self.assertFalse((self.root / "template_jobs").exists())
            with patch.object(api, "_run_admitted_generation", side_effect=RuntimeError):
                api._run_async_dynamic_generation("worker")
            with patch.object(api, "threading") as threads:
                threads.Thread.return_value.start.side_effect = RuntimeError
                with self.assertRaises(RuntimeError):
                    api.generate_from_dynamic_template_async(*args)
            self.assertTrue(gate.acquire(blocking=False))
            status = next(self.root.rglob("generation_job.json"))
            self.assertEqual(json.loads(status.read_text(encoding="utf-8"))["status"], "failed")
