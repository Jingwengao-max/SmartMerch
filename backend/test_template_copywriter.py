import unittest
from pathlib import Path
from unittest.mock import patch

from template_copywriter import _normalize, _prompt, generate_template_copy


class TemplateCopywriterTests(unittest.TestCase):
    def setUp(self):
        self.template = {
            "fields": [
                {"key": "product", "label": "商品图片", "type": "image"},
                {"key": "title", "label": "主标题", "type": "text", "maxChars": 9},
                {
                    "key": "points",
                    "label": "核心卖点",
                    "type": "list",
                    "maxChars": 12,
                    "maxItems": 2,
                },
            ],
        }

    def test_prompt_contains_dynamic_non_image_fields(self):
        prompt = _prompt(self.template)
        self.assertIn("title: 主标题", prompt)
        self.assertIn("points: 核心卖点", prompt)
        self.assertNotIn("product: 商品图片", prompt)
        self.assertIn("不得继承参考海报", prompt)
        self.assertIn("用户提供的品牌、商品名和文字信息具有最高优先级", prompt)
        self.assertIn("硬性字数限制", prompt)
        self.assertIn("最多 9 个字符", prompt)

    def test_normalizes_text_and_list_fields(self):
        result = _normalize({
            "copywriting": [{
                "title": "秋日咖啡",
                "points": ["低温慢烘", "清爽回甘", "第三条不再使用"],
                "unexpected": "不会写入",
            }],
            "warning": "请核对商品信息",
        }, self.template)
        self.assertEqual(result["copywriting"][0]["title"], "秋日咖啡")
        self.assertEqual(
            result["copywriting"][0]["points"],
            ["低温慢烘", "清爽回甘"],
        )
        self.assertNotIn("product", result["copywriting"][0])
        self.assertNotIn("unexpected", result["copywriting"][0])
        self.assertEqual(result["warning"], "")

    def test_normalization_enforces_field_and_list_character_limits(self):
        result = _normalize({
            "copywriting": [{
                "title": "一二三四五六七八九十",
                "points": ["一二三四五六七八九十甲乙丙丁", "短句", "第三条"],
            }],
        }, self.template)
        row = result["copywriting"][0]
        self.assertEqual(row["title"], "一二三四五六七八九")
        self.assertEqual(row["points"], ["一二三四五六七八九十甲乙", "短句"])

    def test_logo_field_gets_a_fallback_when_model_omits_it(self):
        template = {
            "fields": [
                {"key": "title", "label": "主标题", "type": "text", "maxChars": 9},
                {
                    "key": "logo",
                    "label": "品牌/Logo",
                    "type": "text",
                    "maxChars": 24,
                },
            ],
        }
        with patch(
            "template_copywriter._request",
            return_value={"copywriting": [{"title": "青瓷"}], "warning": ""},
        ):
            result = generate_template_copy(
                Path("product.png"),
                template,
                {"brand": "拾光"},
            )
        self.assertEqual(result["copywriting"][0]["logo"], "拾光")


if __name__ == "__main__":
    unittest.main()
