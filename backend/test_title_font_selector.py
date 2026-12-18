import json
import unittest
from pathlib import Path

from template_compiler import compile_analysis
from template_instantiate import instantiate_template
from title_font_selector import (
    TITLE_FONT_GROUPS,
    choose_body_font,
    choose_title_font_group,
    inferred_style_traits,
    score_title_font,
)


ROOT = Path(__file__).resolve().parent


class TitleFontSelectorTests(unittest.TestCase):
    def test_semantic_groups_follow_product_style(self):
        cases = [
            ("柔光粉金女士香水", "luxury"),
            ("桌面式智能摄像设备", "tech"),
            ("中秋国潮茶礼", "chinese"),
            ("企业年度财务报告", "formal"),
            ("极简留白咖啡杯", "minimal"),
        ]
        for title, expected in cases:
            with self.subTest(title=title):
                group, candidates, _ = choose_title_font_group({}, title)
                self.assertEqual(group, expected)
                self.assertEqual(candidates, TITLE_FONT_GROUPS[expected])

    def test_title_uses_rendered_candidate_without_auto_enlarging(self):
        analysis = json.loads(
            (ROOT / "training" / "template_analysis_sample.json").read_text(
                encoding="utf-8"
            )
        )
        template = compile_analysis(analysis)
        document = instantiate_template(
            template,
            {
                "title": "桌面式智能摄像设备",
                "feature": "卖点",
                "footer": "底部",
            },
            product_url="/generated/product.png",
            product_size=(400, 400),
        )
        title = next(item for item in document["elements"] if item["role"] == "title")
        self.assertEqual(title["fontSelection"]["group"], "tech")
        self.assertIn(title["fontFamily"], TITLE_FONT_GROUPS["tech"])
        self.assertLessEqual(
            title["fontSize"],
            title["referenceFontSize"],
        )

    def test_horizontal_title_stays_readable_without_forced_rows(self):
        analysis = json.loads(
            (ROOT / "training" / "template_analysis_sample.json").read_text(
                encoding="utf-8"
            )
        )
        title_observation = next(
            item for item in analysis["observations"]
            if item.get("role") == "title"
        )
        title_observation["bbox"] = [0.1, 0.1, 0.4, 0.12]
        title_observation["style"]["writingMode"] = "horizontal"
        title_observation["style"]["writingModeSource"] = "vision"
        template = compile_analysis(analysis)
        document = instantiate_template(
            template,
            {
                "title": "冰萃随行杯",
                "feature": "卖点",
                "footer": "底部",
            },
            product_url="/generated/product.png",
            product_size=(400, 400),
        )
        title = next(item for item in document["elements"] if item["role"] == "title")
        self.assertEqual(title["content"].replace("\n", ""), "冰萃随行杯")
        self.assertTrue(all(item in {"justify", "left", "center", "right"} for item in title["lineAlignments"]))
        self.assertLess(title["fontSize"], title["referenceFontSize"])

    def test_reference_font_group_is_used_consistently_in_title_ranking(self):
        style = {}
        title = "冰萃随行杯"
        group, candidates, _ = choose_title_font_group(
            style,
            title,
            "xiaowei",
        )
        scores = {
            font_id: score_title_font(
                font_id,
                style,
                title,
                "xiaowei",
            )
            for font_id in candidates
        }
        self.assertEqual(group, "luxury")
        self.assertTrue(all(item["group"] == group for item in scores.values()))
        self.assertGreater(
            scores["heart_serif"]["styleScore"],
            scores["qingke"]["styleScore"],
        )

    def test_manual_title_font_has_priority(self):
        analysis = json.loads(
            (ROOT / "training" / "template_analysis_sample.json").read_text(
                encoding="utf-8"
            )
        )
        template = compile_analysis(analysis)
        title_layer = next(
            layer for layer in template["layers"]
            if layer["role"] == "title"
        )
        title_layer["style"]["fontId"] = "kuaile"
        title_layer["style"]["fontSelection"] = "manual"
        document = instantiate_template(
            template,
            {
                "title": "桌面式智能摄像设备",
                "feature": "卖点",
                "footer": "底部",
            },
            product_url="/generated/product.png",
            product_size=(400, 400),
        )
        title = next(item for item in document["elements"] if item["role"] == "title")
        self.assertEqual(title["fontFamily"], "kuaile")
        self.assertNotIn("fontSelection", title)

    def test_style_scores_rank_fonts_before_rendered_size(self):
        style = {"adjectives": ["奢华", "精致"]}
        title = "柔光粉金女士香水"
        scores = {
            font_id: score_title_font(font_id, style, title)["styleScore"]
            for font_id in TITLE_FONT_GROUPS["luxury"]
        }
        self.assertGreater(scores["heart_serif"], scores["qingke"])
        self.assertIn("luxury", inferred_style_traits(style, title))

    def test_body_font_is_one_readable_font_per_style(self):
        expected = {
            "极简留白咖啡杯": "sans",
            "柔光粉金女士香水": "serif",
            "中秋国潮茶礼": "wenkai",
            "桌面式智能摄像设备": "clear_gothic",
            "企业年度财务报告": "neo_xihei",
        }
        for title, font_id in expected.items():
            with self.subTest(title=title):
                self.assertEqual(
                    choose_body_font({}, title)["fontId"],
                    font_id,
                )


if __name__ == "__main__":
    unittest.main()
