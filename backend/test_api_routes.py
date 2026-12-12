import unittest

from api import app


class ApiRouteContractTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
