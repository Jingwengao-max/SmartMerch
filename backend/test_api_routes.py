import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Request, Response

import api as api_module
from api import app
from auth import require_template_admin
from services.asset_access import create_job, generated_asset


class ApiRouteContractTests(unittest.TestCase):
    @staticmethod
    def request(cookie: str = "") -> Request:
        return Request({"type": "http", "headers": [(b"cookie", cookie.encode())]})

    def test_cutout_routes_remain_registered_after_modularization(self):
        paths = app.openapi()["paths"]
        self.assertIn("post", paths["/api/cutout"])
        self.assertIn("post", paths["/api/jobs/{job_id}/refine-cutout"])

    def test_copywriting_routes_remain_registered_after_modularization(self):
        paths = app.openapi()["paths"]
        self.assertIn("post", paths["/api/analyze-copy"])
        self.assertIn("post", paths["/api/copy"])
        self.assertIn("post", paths["/api/translate"])
        self.assertIn("post", paths["/api/copy/refine"])

    def test_system_routes_remain_registered_after_modularization(self):
        paths = app.openapi()["paths"]
        self.assertIn("get", paths["/api/health"])
        self.assertIn("get", paths["/api/styles"])
        self.assertIn("get", paths["/api/fonts"])
        self.assertIn("get", paths["/api/ai-models"])

    def test_generation_route_remains_registered_after_modularization(self):
        paths = app.openapi()["paths"]
        self.assertIn("post", paths["/api/generate"])

    def test_local_template_and_editor_routes_survive_sync(self):
        paths = app.openapi()["paths"]
        self.assertIn("post", paths["/api/templates/compile"])
        self.assertIn("post", paths["/api/templates/analyze-reference"])
        self.assertIn("post", paths["/api/templates/{template_id}/generate"])
        self.assertIn("post", paths["/api/templates/{template_id}/generate-async"])
        self.assertIn("get", paths["/api/generation-jobs/{job_id}"])
        self.assertIn("post", paths["/api/editor-assets"])
        self.assertIn("post", paths["/api/editor/background-texture"])

    def test_generation_status_route_returns_job_for_its_owner(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            job_id = "abcd1234abcd"
            job_dir = root / "template_jobs" / job_id
            response = Response()
            create_job(job_dir, self.request(), response)
            cookie = response.headers["set-cookie"].split(";", 1)[0]
            job = {"jobId": job_id, "status": "running", "events": []}
            with patch.object(api_module, "GENERATED_DIR", root), patch.object(
                api_module,
                "get_generation_job",
                return_value=job,
            ):
                self.assertEqual(
                    api_module.generation_job_status(
                        job_id,
                        self.request(cookie),
                    ),
                    job,
                )
                with self.assertRaises(HTTPException) as denied:
                    api_module.generation_job_status(job_id, self.request())
                self.assertEqual(denied.exception.status_code, 404)


class AssetAccessTests(unittest.TestCase):
    @staticmethod
    def request(cookie: str = "") -> Request:
        return Request({"type": "http", "headers": [(b"cookie", cookie.encode())]})

    def test_only_the_creating_browser_can_read_job_assets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            job_dir = root / "template_jobs" / "abcd1234abcd"
            response = Response()
            create_job(job_dir, self.request(), response)
            cookie = response.headers["set-cookie"].split(";", 1)[0]
            asset = job_dir / "preview.png"

            generated_asset(root, asset, self.request(cookie))
            for path, request in [
                (asset, self.request()),
                (job_dir / ".owner", self.request(cookie)),
                (root / "templates" / "shared.json", self.request(cookie)),
            ]:
                with self.assertRaises(HTTPException) as denied:
                    generated_asset(root, path, request)
                self.assertEqual(denied.exception.status_code, 404)

    def test_template_manager_uses_account_id(self):
        request = self.request()
        with patch.dict(os.environ, {"SMARTMERCH_TEMPLATE_ADMIN_IDS": "admin-id"}):
            with patch("auth.get_current_user", return_value={"id": "admin-id"}):
                require_template_admin(request)
            with patch("auth.get_current_user", return_value={"id": "other-id"}):
                with self.assertRaises(HTTPException) as denied:
                    require_template_admin(request)
                self.assertEqual(denied.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
