import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Request, Response, UploadFile

from PIL import Image

import api as api_module
import works
from api import app
from routers.cutout import create_cutout_router
from services.asset_access import create_job, generated_asset
from services.rendering import PosterRenderer


class ApiRouteContractTests(unittest.TestCase):
    def test_home_prefers_vue_entry_over_legacy_page(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dist, web = root / "dist", root / "web"
            dist.mkdir()
            web.mkdir()
            (dist / "index.html").write_text("Vue")
            (web / "index.html").write_text("Legacy")
            with patch.object(api_module, "FRONTEND_DIR", dist), patch.object(api_module, "WEB_DIR", web):
                self.assertEqual(api_module.index().path, dist / "index.html")
                self.assertEqual(api_module.frontend("studio").path, dist / "index.html")

    def test_home_without_build_preserves_legacy_and_api_fallbacks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(api_module, "FRONTEND_DIR", root / "dist"), patch.object(api_module, "WEB_DIR", root):
                self.assertEqual(api_module.index()["health"], "/api/health")
                (root / "index.html").write_text("Legacy")
                self.assertEqual(api_module.index().path, root / "index.html")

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

    def test_works_asset_whitelist_accepts_decorations_library(self):
        prefix, relative = works._classify_url("/decorations/real/photo__001.png")
        self.assertEqual(prefix, "/decorations/")
        self.assertEqual(relative, "real/photo__001.png")
        self.assertTrue(works._source_file(prefix, relative).is_file())

class StudioRegressionTests(unittest.TestCase):
    def test_render_rejects_invalid_allocation_before_creating_images(self):
        root = Path(".")
        renderer = PosterRenderer(
            generated_dir=root, works_dir=root, decoration_dir=root, poster_design_dir=root,
        )
        canvas = {"width": 1080, "height": 1440}
        layer = {"type": "shape", "shape": "soft-shadow", "width": 400, "height": 500}
        cases = [
            {"canvas": {"width": 4096, "height": 4096}, "elements": []},
            {"canvas": canvas, "elements": [{**layer, "width": 5000}]},
            {"canvas": canvas, "elements": [{**layer, "blur": 2000}]},
            {"canvas": canvas, "elements": [{**layer, "width": 4000, "height": 2500, "blur": 0, "rotation": 45}]},
            {"canvas": canvas, "elements": [{**layer, "width": 2000, "height": 2000}] * 25},
        ]
        for document in cases:
            with self.subTest(canvas=document["canvas"], layers=len(document["elements"])):
                with patch("services.rendering.Image.new") as allocate:
                    with self.assertRaises(ValueError):
                        renderer.render(document)
                    allocate.assert_not_called()

    def test_save_carries_undo_assets_into_the_next_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            old_asset = root / "work" / "first" / "removed.png"
            old_asset.parent.mkdir(parents=True)
            old_asset.write_bytes(b"deleted image")
            old_url = "/works-static/work/first/removed.png"
            empty_document = {"canvas": {"width": 1080, "height": 1440}, "elements": []}
            with patch.multiple(works, WORKS_DIR=root, STAGING_DIR=root / ".staging"):
                with patch.object(works, "_render_preview"):
                    staging, _, saved, urls = works._build_staging(
                        "work", "second", "first", empty_document, AssetAccessTests.request(), [old_url],
                    )
                    works._commit_version(staging, staging / "work" / "second", "work", "second")
                    works._cleanup_staging_parent(staging)
                    self.assertEqual(saved, empty_document)
                    self.assertEqual((root / "work" / "second" / "asset_0.png").read_bytes(), b"deleted image")
                    restored_url = urls[old_url]
                    self.assertEqual(restored_url, "/works-static/work/second/asset_0.png")
                    restored = {**saved, "elements": [{"type": "image", "src": restored_url}]}
                    staging, _, _, next_urls = works._build_staging(
                        "work", "third", "second", restored, AssetAccessTests.request(), [],
                    )
                    self.assertEqual(next_urls[restored_url], "/works-static/work/third/asset_0.png")
                    works._cleanup_staging_parent(staging)

    def test_manual_cutout_uses_the_same_exif_orientation_as_automatic_cutout(self):
        with tempfile.TemporaryDirectory() as temporary:
            job_id = "abcd1234abcd"
            job_dir = Path(temporary) / job_id
            job_dir.mkdir()
            source = Image.new("RGB", (12, 20))
            exif = source.getexif()
            exif[274] = 6
            source.save(job_dir / "source.jpg", exif=exif)
            Image.new("RGBA", (20, 12), (0, 0, 0, 255)).save(job_dir / "product_cutout_full.png")
            mask = job_dir / "mask.png"
            Image.new("L", (20, 12)).save(mask)
            router = create_cutout_router(Path(temporary), str)
            refine = next(route.endpoint for route in router.routes if route.path == "/api/jobs/{job_id}/refine-cutout")
            with patch("routers.cutout.require_job"), patch("routers.cutout.refine_cutout_with_masks") as combine:
                combine.return_value = Image.new("RGBA", (20, 12), (0, 0, 0, 255))
                with mask.open("rb") as keep, mask.open("rb") as erase:
                    refine(AssetAccessTests.request(), job_id, UploadFile(keep), UploadFile(erase))
                original, automatic, keep, erase = combine.call_args.args
                self.assertEqual([image.size for image in (original, automatic, keep, erase)], [(20, 12)] * 4)


if __name__ == "__main__":
    unittest.main()
