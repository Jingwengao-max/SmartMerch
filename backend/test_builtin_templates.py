import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

import api as api_module


class BuiltinTemplateTests(unittest.TestCase):
    def test_repository_ships_the_five_ordered_read_only_templates(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(api_module, "DYNAMIC_TEMPLATE_DIR", Path(temporary)):
                summaries = api_module.dynamic_templates()["templates"]
            self.assertEqual(
                [item["name"] for item in summaries],
                ["对比感", "俏皮", "繁美", "复古风味", "冷淡"],
            )
            self.assertEqual(
                [(item["layerCount"], item["fieldCount"]) for item in summaries],
                [(10, 7), (11, 8), (17, 12), (12, 10), (12, 8)],
            )
            self.assertTrue(all(item["builtin"] for item in summaries))
            self.assertTrue(all(item.get("previewUrl") for item in summaries))
            detail = api_module.dynamic_template("reference-1796653724454")
            self.assertTrue(detail["builtin"])
            self.assertEqual(detail["name"], "繁美")

    def test_builtin_templates_cannot_be_updated_or_overwritten(self):
        template_id = "reference-1796698122623"
        with self.assertRaises(HTTPException) as update_error:
            api_module.update_poster_template(template_id, {"name": "不允许修改"})
        self.assertEqual(update_error.exception.status_code, 403)
        with self.assertRaises(HTTPException) as overwrite_error:
            api_module.save_poster_template({
                "templateId": template_id,
                "template": {"templateId": template_id},
            })
        self.assertEqual(overwrite_error.exception.status_code, 403)
        self.assertTrue(api_module.dynamic_template(template_id)["builtin"])
        self.assertEqual(api_module.dynamic_template(template_id)["name"], "对比感")


if __name__ == "__main__":
    unittest.main()
