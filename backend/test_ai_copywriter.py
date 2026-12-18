import unittest

from ai_copywriter import _refine_prompt, _system_prompt, _validate


class AiCopywriterTests(unittest.TestCase):
    def test_style2_prompts_include_hard_character_limits(self):
        prompt = _system_prompt("style2")
        self.assertIn("硬性字数限制", prompt)
        self.assertIn("name（商品名）：最多 9 个字符", prompt)
        self.assertIn(
            "sellingPoints（卖点）：最多 3 条，每条最多 8 个字符",
            prompt,
        )
        self.assertIn("硬性字数限制", _refine_prompt("style2"))

    def test_validate_truncates_text_and_list_items_to_field_limits(self):
        result = _validate({
            "copywriting": [{
                "name": "一二三四五六七八九十",
                "slogan": "甲" * 40,
                "intro": "乙" * 100,
                "sellingPoints": ["一" * 12, "二", "三", "四"],
                "sellingPointsEn": ["a" * 40],
            }],
        }, style="style2")
        row = result["copywriting"][0]
        self.assertEqual(len(row["name"]), 9)
        self.assertEqual(len(row["slogan"]), 20)
        self.assertEqual(len(row["intro"]), 60)
        self.assertEqual(len(row["sellingPoints"]), 3)
        self.assertTrue(all(len(item) <= 8 for item in row["sellingPoints"]))
        self.assertTrue(all(len(item) <= 28 for item in row["sellingPointsEn"]))


if __name__ == "__main__":
    unittest.main()
