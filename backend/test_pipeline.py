import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from font_catalog import FONT_CATALOG, public_font_catalog, resolve_font_path
from layout_engine import extract_product_features, load_templates, make_candidate
from main import (
    _detect_border_background,
    _needs_background_removal,
    _remove_uniform_background,
    _run_rembg,
    _soften_alpha_edges,
    cutout,
    render,
)
from poster_design_adapter import normalize_template
from poster_design_source import available, list_templates, load_template
from quality_evaluator import evaluate_document
from text_box import text_box_report


class PosterPipelineTests(unittest.TestCase):
    def test_cloud_persistence_is_optional(self):
        from cloud_persistence import cloud_persistence_configured, save_job

        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(cloud_persistence_configured())
            self.assertFalse(save_job({"job_id": "local", "status": "complete"}))

    def test_cloud_persistence_accepts_current_supabase_secret_key(self):
        from cloud_persistence import save_job

        response = Mock()
        response.raise_for_status.return_value = None
        with patch.dict(os.environ, {
            "SUPABASE_URL": "https://project.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_server-only",
        }, clear=True), patch("cloud_persistence.requests.post", return_value=response) as post:
            self.assertTrue(save_job({"job_id": "cloud", "status": "complete"}))

        headers = post.call_args.kwargs["headers"]
        self.assertEqual(headers["apikey"], "sb_secret_server-only")
        self.assertNotIn("Authorization", headers)

    def test_bundled_font_catalog_is_renderable_and_portable(self):
        from layout_engine import load_font

        catalog = public_font_catalog()
        self.assertGreaterEqual(len(catalog), 15)
        self.assertEqual(len(catalog), len(FONT_CATALOG))
        self.assertEqual(len({item["id"] for item in catalog}), len(catalog))
        for font_id in FONT_CATALOG:
            path = resolve_font_path(font_id, 700)
            self.assertTrue(path.is_file(), path)
            font = load_font(32, 700, font_id)
            left, top, right, bottom = font.getbbox("海报")
            self.assertGreater(right - left, 0)
            self.assertGreater(bottom - top, 0)
            left, top, right, bottom = font.getbbox("Poster")
            self.assertGreater(right - left, 0)
            self.assertGreater(bottom - top, 0)
        self.assertIn("noto-sans", resolve_font_path("hei").name)

    def test_translation_reuses_unified_ai_configuration(self):
        from ai_copywriter import translate_with_ai

        response = Mock()
        response.status_code = 200
        response.ok = True
        response.json.return_value = {
            "choices": [{"message": {"content": '{"translation":"Strawberry Danish"}'}}],
        }
        with patch.dict(os.environ, {
            "AI_API_URL": "https://example.test/v1",
            "AI_API_KEY": "unified-secret",
            "AI_MODEL": "vision-model",
        }, clear=True), patch("requests.post", return_value=response) as post:
            translated = translate_with_ai("草莓丹麦")

        self.assertEqual(translated, "Strawberry Danish")
        self.assertEqual(post.call_args.args[0], "https://example.test/v1/chat/completions")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "vision-model")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer unified-secret")

    def test_visual_copy_contract_matches_current_poster(self):
        from ai_copywriter import _validate

        result = _validate({
            "category": "丹麦酥",
            "copywriting": [{
                "english_name": "Strawberry Danish",
                "chinese_name": "草莓奶油丹麦",
                "selling_points": ["新鲜草莓", "层层起酥", "奶油香滑", "不会进入海报"],
                "footer": "现烤现卖",
                "launch_text": "新品上市",
                "badge_text": "NEW!",
            }],
        })
        option = result["copywriting"][0]
        self.assertNotIn("title", option)
        self.assertEqual(option["subtitle"], "草莓奶油丹麦")
        self.assertEqual(len(option["sellingPoints"]), 3)
        self.assertTrue(all(len(point) <= 10 for point in option["sellingPoints"]))
        self.assertEqual(option["launchText"], "新品上市")

    def test_style_models_are_registered_and_distinct(self):
        from learned_layout import MODEL_FILES, load_model_for

        self.assertIn("editorial", MODEL_FILES)
        self.assertIn("style2", MODEL_FILES)
        self.assertIn("retro", MODEL_FILES)
        self.assertNotIn("minimal", MODEL_FILES)
        editorial = load_model_for("editorial")
        retro = load_model_for("retro")
        self.assertEqual(editorial["style"]["name"], "bakery-editorial")
        self.assertEqual(retro["style"]["name"], "retro")
        self.assertNotEqual(editorial["regions"]["product"], retro["regions"]["product"])
        with self.assertRaises(ValueError):
            load_model_for("minimal")
        with self.assertRaises(ValueError):
            load_model_for("does-not-exist")
    def test_create_document_uses_style_regions(self):
        from learned_layout import create_document

        common = dict(mean_rgb=(200, 120, 140), product_size=(500, 700))
        editorial = create_document(
            "job-a", "/p.png", "/bg.jpg", **common,
            copy={"title": "Test Product", "subtitle": "测试商品",
                  "sellingPoints": ["卖点一", "卖点二"], "footer": "品牌口号"},
            style="editorial",
        )
        retro = create_document(
            "job-b", "/p.png", "/bg.jpg", **common,
            copy={"title": "TEST PRODUCT", "subtitle": "测试商品",
                  "slogan": "简洁口号", "feature": "清晰卖点"},
            style="retro",
        )
        product_a = next(item for item in editorial["elements"] if item["role"] == "product")
        product_b = next(item for item in retro["elements"] if item["role"] == "product")
        self.assertNotEqual((product_a["x"], product_a["y"]), (product_b["x"], product_b["y"]))

        magazine = create_document(
            "job-c", "/p.png", "/bg.jpg", **common,
            copy={"title": "TEST", "subtitle": "测试商品",
                  "sellingPoints": ["这是一条超过十个字的卖点文案"]}, style="editorial",
        )
        magazine_point = next(item for item in magazine["elements"] if item.get("role") == "sellingPoint")
        self.assertLessEqual(len(magazine_point["content"]), 10)
        self.assertNotIn("\n", magazine_point["content"])

    def test_learned_layout_uses_one_body_font(self):
        from learned_layout import create_document

        document = create_document(
            "body-font",
            "/product.png",
            "/background.jpg",
            product_size=(500, 700),
            mean_rgb=(200, 120, 140),
            copy={
                "name": "桌面式智能摄像设备",
                "slogan": "清晰稳定 广角追踪",
                "intro": "产品介绍",
                "sellingPoints": ["广角镜头", "智能追踪", "稳定画面"],
            },
            style="style2",
        )
        body_texts = [
            item for item in document["elements"]
            if item.get("type") == "text" and item.get("fontScope") == "body"
        ]
        self.assertTrue(body_texts)
        self.assertEqual(len({item["fontFamily"] for item in body_texts}), 1)
        for item in body_texts:
            self.assertTrue(text_box_report(item)["fits"])

    def test_wrapped_copy_keeps_raw_source_for_live_editor_reflow(self):
        from learned_layout import create_document

        source = "这是一段因为横向空间不足而被自动分成多行的商品介绍文案"
        document = create_document(
            job_id="reflow-source",
            product_url="/product.png",
            background_url="/background.jpg",
            product_size=(500, 700),
            mean_rgb=(200, 120, 140),
            copy={
                "name": "桌面式智能摄像设备",
                "slogan": "清晰稳定",
                "intro": source,
                "sellingPoints": ["广角", "智能", "稳定"],
            },
            style="style2",
        )
        intro = next(item for item in document["elements"] if item["id"] == "intro")
        self.assertEqual(intro["sourceContent"], source)
        self.assertTrue(intro["autoReflow"])
        self.assertEqual(intro["preferredFontSize"], intro["fontSize"])
        self.assertEqual(
            intro["preferredLineHeight"],
            round(intro["fontSize"] * 1.18),
        )
    @unittest.skip("Title tests live in test_title_layout.py")
    def test_style2_first_title_keeps_strict_row_major_flow(self):
        from learned_layout import create_document, load_models_for

        model = load_models_for("style2")[0]
        for title in (
            "云台", "高清云台", "智能高清云台", "智能高清云台摄像机",
            "桌面式智能摄像设备", "专业级智能高清云摄",
        ):
            with self.subTest(title=title):
                document = create_document(
                    job_id="style2-title",
                    product_url="/product.png",
                    background_url="/background.jpg",
                    product_size=(600, 800),
                    mean_rgb=(150, 180, 180),
                    copy={
                        "name": title,
                        "slogan": "广角覆盖无死角\n精准追踪不偏移",
                        "intro": "固定的商品介绍文字。",
                        "sellingPoints": ["广角镜头", "智能追踪", "稳定画面"],
                    },
                    style="style2",
                    model=model,
                    variant_index=0,
                    variant_count=4,
                )
                heading = next(item for item in document["elements"] if item["id"] == "product-name")
                product = next(item for item in document["elements"] if item["role"] == "product")
                lines = heading["content"].splitlines()
                line_lengths = [len(line) for line in lines]

                self.assertEqual("".join(lines), title)
                self.assertLessEqual(len(lines), 3)
                self.assertEqual(line_lengths, sorted(line_lengths, reverse=True))
                self.assertEqual((heading["textAlign"], heading["verticalAlign"]), ("left", "top"))
                self.assertGreater(heading["zIndex"], product["zIndex"])
                self.assertLessEqual(heading["y"] + heading["height"], product["y"])
                self.assertEqual(heading["height"], heading["lineHeight"] * len(lines))
                self.assertGreaterEqual(heading["fontSize"], 100)
                expected_counts = {
                    1: [1], 2: [2], 3: [3], 4: [2, 2], 5: [3, 2],
                    6: [3, 3], 7: [4, 3], 8: [4, 4], 9: [3, 3, 3],
                }[len(title)]
                self.assertEqual(line_lengths, expected_counts)
                self.assertEqual(len(heading["lineSpacings"]), len(lines))
                self.assertTrue(all(value >= 0 for value in heading["lineSpacings"]))
                from layout_engine import load_font
                probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
                font = load_font(heading["fontSize"], heading["fontWeight"], heading.get("fontFamily"))
                for line, spacing in zip(lines, heading["lineSpacings"]):
                    if len(line) <= 1:
                        continue
                    span = probe.textlength(line, font=font) + spacing * (len(line) - 1)
                    self.assertAlmostEqual(span, heading["width"], delta=2)

    @unittest.skip("Title tests live in test_title_layout.py")
    def test_style2_title_fixed_distribution_and_semantic_tokens(self):
        from learned_layout import _semantic_tokens, _split_fixed_title

        expected = {
            1: [1], 2: [2], 3: [3], 4: [2, 2], 5: [3, 2],
            6: [3, 3], 7: [4, 3], 8: [4, 4], 9: [3, 3, 3],
        }
        source = "桌面式智能摄像设备"
        for length, counts in expected.items():
            with self.subTest(length=length):
                title = source[:length]
                lines = _split_fixed_title(title)
                self.assertEqual([len(line) for line in lines], counts)
                self.assertEqual("".join(lines), title)
                self.assertEqual(
                    [len(line) for line in lines],
                    sorted((len(line) for line in lines), reverse=True),
                )
        self.assertEqual(
            _semantic_tokens(source),
            (["桌面式", "智能", "摄像", "设备"], ""),
        )

    @unittest.skip("Title tests live in test_title_layout.py")
    def test_style2_title_is_limited_to_nine_characters(self):
        from learned_layout import create_document, load_models_for

        title = "桌面式智能超高清摄像设备"
        document = create_document(
            job_id="style2-long-title",
            product_url="/product.png",
            background_url="/background.jpg",
            product_size=(600, 800),
            mean_rgb=(150, 180, 180),
            copy={"name": title, "slogan": "清晰稳定\n广角追踪", "intro": "商品介绍。", "sellingPoints": []},
            style="style2",
            model=load_models_for("style2")[0],
            variant_index=0,
            variant_count=4,
        )
        heading = next(item for item in document["elements"] if item["id"] == "product-name")
        self.assertEqual(heading["content"].replace("\n", ""), title[:9])
        self.assertEqual([len(line) for line in heading["content"].splitlines()], [3, 3, 3])

    @unittest.skip("Title tests live in test_title_layout.py")
    def test_style2_slogan_preserves_explicit_line_order(self):
        from learned_layout import create_document, load_models_for

        slogan = "新鲜直达\n美味随行"
        document = create_document(
            job_id="style2-slogan",
            product_url="/product.png",
            background_url="/background.jpg",
            product_size=(600, 800),
            mean_rgb=(150, 180, 180),
            copy={"name": "精品礼盒", "slogan": slogan, "intro": "商品介绍。", "sellingPoints": []},
            style="style2",
            model=load_models_for("style2")[0],
            variant_index=0,
            variant_count=4,
        )
        element = next(item for item in document["elements"] if item["id"] == "slogan")
        self.assertEqual(element["content"], slogan)

    def test_transparent_input_and_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "product.png"
            output = Path(temporary) / "cutout.png"
            image = Image.new("RGBA", (300, 500), (0, 0, 0, 0))
            ImageDraw.Draw(image).ellipse(
                (60, 30, 239, 469),
                fill=(245, 180, 195, 255),
            )
            image.save(source)
            product = cutout(source, output)
            self.assertEqual(product.size, (180, 440))
            self.assertTrue(output.exists())

            templates = load_templates()
            self.assertEqual(len(templates), 3)
            features = extract_product_features(product)
            self.assertEqual(features["shape"], "vertical")
            options = [
                make_candidate(template, product, "粉色随行杯", "把喜欢的颜色带进每一天")
                for template in templates
            ]
            for option in options:
                self.assertEqual(option["score"], option["score"])  # 非 NaN
            poster = render(product, max(options, key=lambda item: item["score"]), "粉色随行杯", "把喜欢的颜色带进每一天", "产品展示")
            self.assertEqual(poster.size, (1080, 1440))

    def test_semi_transparent_cutout_skips_rembg_but_solidifies_interior(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "glass-product.png"
            output = Path(temporary) / "cutout.png"
            image = Image.new("RGBA", (300, 400), (0, 0, 0, 0))
            ImageDraw.Draw(image).ellipse(
                (45, 35, 254, 364),
                fill=(120, 190, 220, 150),
            )
            image.save(source)
            self.assertFalse(_needs_background_removal(image))
            with patch(
                "main._run_rembg",
                side_effect=AssertionError("semi-transparent alpha must be preserved"),
            ):
                product = cutout(source, output)
            self.assertTrue(output.is_file())
            center = product.getpixel((product.width // 2, product.height // 2))
            self.assertEqual(center[3], 255)

    def test_semi_transparent_cutout_keeps_internal_boundaries_transparent(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "hollow-product.png"
            output = Path(temporary) / "cutout.png"
            image = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            draw.ellipse((20, 20, 379, 379), fill=(150, 180, 200, 90))
            draw.ellipse((100, 100, 299, 299), fill=(0, 0, 0, 0))
            image.save(source)
            product = cutout(source, output)
            center = product.getpixel((product.width // 2, product.height // 2))
            self.assertEqual(center[3], 0)
            ring = product.getpixel((product.width // 8, product.height // 2))
            self.assertEqual(ring[3], 255)
            self.assertEqual(product.getpixel((0, 0))[3], 0)

    def test_transparent_margin_still_runs_background_removal(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "product.png"
            output = Path(temporary) / "cutout.png"
            image = Image.new("RGBA", (420, 456), (0, 0, 0, 0))
            ImageDraw.Draw(image).rounded_rectangle(
                (30, 30, 390, 426),
                radius=20,
                fill=(215, 170, 185, 255),
            )
            image.save(source)
            self.assertTrue(_needs_background_removal(image))

            def fake_remove(current):
                result = Image.new("RGBA", current.size, (0, 0, 0, 0))
                ImageDraw.Draw(result).ellipse(
                    (100, 80, 320, 400),
                    fill=(215, 170, 185, 255),
                )
                return result

            with patch("main._run_rembg", side_effect=fake_remove) as remove_mock:
                product = cutout(source, output)
            remove_mock.assert_called_once()
            self.assertEqual(product.size, (221, 321))
            self.assertTrue(output.is_file())

    def test_uniform_product_background_is_keyed_without_segmentation_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "product.png"
            output = Path(temporary) / "cutout.png"
            image = Image.new("RGBA", (300, 300), (245, 245, 245, 255))
            ImageDraw.Draw(image).ellipse(
                (50, 60, 249, 239),
                fill=(210, 90, 120, 255),
            )
            image.save(source)
            self.assertEqual(
                _detect_border_background(image),
                (245, 245, 245),
            )
            with patch(
                "main._run_rembg",
                side_effect=AssertionError("flat background should not use rembg"),
            ):
                product = cutout(source, output)
            self.assertEqual(product.size, (200, 180))
            self.assertEqual(product.getpixel((1, 1))[3], 0)
            self.assertEqual(product.getpixel((100, 90))[3], 255)

    def test_near_white_product_interior_survives_white_backdrop_keying(self):
        source = Image.new("RGBA", (220, 220), (255, 255, 255, 255))
        draw = ImageDraw.Draw(source)
        draw.rounded_rectangle(
            (45, 35, 174, 184),
            radius=18,
            fill=(247, 247, 247, 255),
            outline=(130, 130, 130, 255),
            width=4,
        )

        keyed, removed = _remove_uniform_background(
            source,
            (255, 255, 255),
        )

        self.assertGreater(removed, 0)
        self.assertEqual(keyed.getpixel((2, 2))[3], 0)
        self.assertEqual(keyed.getpixel((110, 110))[3], 255)

    def test_pure_white_enclosed_backdrop_is_still_removed(self):
        source = Image.new("RGBA", (220, 220), (255, 255, 255, 255))
        draw = ImageDraw.Draw(source)
        draw.ellipse(
            (35, 25, 184, 194),
            outline=(90, 90, 90, 255),
            width=10,
        )

        keyed, _ = _remove_uniform_background(
            source,
            (255, 255, 255),
        )

        self.assertEqual(keyed.getpixel((110, 110))[3], 0)
        self.assertEqual(keyed.getpixel((40, 110))[3], 255)
        self.assertEqual(keyed.getpixel((2, 2))[3], 0)

    def test_cutout_can_preserve_full_size_alpha_for_manual_editing(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "product.png"
            output = Path(temporary) / "cutout.png"
            alpha = Path(temporary) / "product-alpha.png"
            image = Image.new("RGBA", (300, 300), (245, 245, 245, 255))
            ImageDraw.Draw(image).ellipse(
                (50, 60, 249, 239),
                fill=(210, 90, 120, 255),
            )
            image.save(source)
            with patch(
                "main._run_rembg",
                side_effect=AssertionError("flat background should not use rembg"),
            ):
                cutout(source, output, alpha_target=alpha)
            self.assertTrue(output.is_file())
            self.assertTrue(alpha.is_file())
            with Image.open(alpha) as full_alpha:
                self.assertEqual(full_alpha.size, image.size)
                self.assertEqual(full_alpha.getpixel((1, 1))[3], 0)

    def test_large_product_is_segmented_at_bounded_size_then_restored(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "large.png"
            output = Path(temporary) / "cutout.png"
            full = Path(temporary) / "cutout-full.png"
            Image.new("RGB", (2400, 1600), (120, 90, 70)).save(source)

            def fake_rembg(image):
                self.assertEqual(image.size, (1024, 683))
                return Image.new("RGBA", image.size, (120, 90, 70, 255))

            with patch.dict(
                os.environ,
                {"PRODUCT_CUTOUT_MAX_EDGE": "1024"},
                clear=False,
            ), patch("main._detect_border_background", return_value=None), patch(
                "main._run_rembg",
                side_effect=fake_rembg,
            ):
                result = cutout(source, output, alpha_target=full)

            self.assertEqual(result.size, (2400, 1600))
            with Image.open(full) as opened:
                self.assertEqual(opened.size, (2400, 1600))

    def test_precut_product_is_reused_without_segmentation(self):
        from api import _use_precut_product

        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "precut.png"
            target = Path(temporary) / "product.png"
            image = Image.new("RGBA", (200, 180), (0, 0, 0, 0))
            ImageDraw.Draw(image).ellipse((40, 30, 159, 149), fill=(180, 70, 50, 200))
            image.save(source)
            product = _use_precut_product(source, target)
            self.assertTrue(target.is_file())
            self.assertEqual(product.mode, "RGBA")
            self.assertEqual(product.getchannel("A").getextrema()[0], 0)
            self.assertLess(product.width, image.width)

    def test_product_rembg_uses_high_quality_postprocessing(self):
        source = Image.new("RGBA", (32, 32), (120, 80, 60, 255))
        result = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        with patch.dict(os.environ, {
            "PRODUCT_CUTOUT_MODEL": "birefnet-general-lite",
            "PRODUCT_ALPHA_MATTING": "false",
        }, clear=False), patch("main._REMBG_SESSION", None), patch(
            "main._REMBG_MODEL",
            "",
        ), patch("rembg.new_session", return_value=object()) as new_session, patch(
            "rembg.remove",
            return_value=result,
        ) as remove:
            output = _run_rembg(source)
        new_session.assert_called_once_with("birefnet-general-lite")
        self.assertEqual(output.mode, "RGBA")
        self.assertTrue(remove.call_args.kwargs["post_process_mask"])
        self.assertTrue(remove.call_args.kwargs["decontaminate"])

    def test_product_cutout_defaults_to_fast_balanced_model(self):
        source = Image.new("RGBA", (32, 32), (120, 80, 60, 255))
        result = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        with patch.dict(os.environ, {}, clear=True), patch(
            "main._REMBG_SESSION",
            None,
        ), patch("main._REMBG_MODEL", ""), patch(
            "rembg.new_session",
            return_value=object(),
        ) as new_session, patch("rembg.remove", return_value=result):
            _run_rembg(source)
        new_session.assert_called_once_with("isnet-general-use")

    def test_product_alpha_matting_runs_adaptively_for_hard_masks(self):
        source = Image.new("RGBA", (32, 32), (120, 80, 60, 255))
        fast = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        ImageDraw.Draw(fast).ellipse(
            (8, 8, 23, 23),
            fill=(120, 80, 60, 255),
        )
        refined = _soften_alpha_edges(fast)
        with patch.dict(os.environ, {
            "PRODUCT_ALPHA_MATTING": "auto",
            "PRODUCT_VITMATTE": "0",
        }, clear=False), patch("main._REMBG_SESSION", None), patch(
            "main._REMBG_MODEL",
            "",
        ), patch("rembg.new_session", return_value=object()), patch(
            "rembg.remove",
            side_effect=[fast, refined],
        ) as remove:
            _run_rembg(source)
        self.assertEqual(remove.call_count, 2)
        self.assertFalse(remove.call_args_list[0].kwargs["alpha_matting"])
        self.assertFalse(remove.call_args_list[0].kwargs["post_process_mask"])
        self.assertTrue(remove.call_args_list[1].kwargs["alpha_matting"])
        self.assertFalse(remove.call_args_list[1].kwargs["post_process_mask"])

    def test_product_adaptive_mode_skips_second_inference_for_soft_mask(self):
        source = Image.new("RGBA", (32, 32), (120, 80, 60, 255))
        fast_binary = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        ImageDraw.Draw(fast_binary).ellipse(
            (8, 8, 23, 23),
            fill=(120, 80, 60, 255),
        )
        soft = _soften_alpha_edges(fast_binary)
        with patch.dict(os.environ, {
            "PRODUCT_ALPHA_MATTING": "auto",
            "PRODUCT_VITMATTE": "0",
        }, clear=False), patch("main._REMBG_SESSION", None), patch(
            "main._REMBG_MODEL",
            "",
        ), patch("rembg.new_session", return_value=object()), patch(
            "rembg.remove",
            return_value=soft,
        ) as remove:
            _run_rembg(source)
        self.assertEqual(remove.call_count, 1)
        self.assertFalse(remove.call_args.kwargs["alpha_matting"])
        self.assertFalse(remove.call_args.kwargs["post_process_mask"])

    def test_product_cutout_softens_binary_alpha_edges(self):
        source = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        ImageDraw.Draw(source).ellipse(
            (30, 30, 169, 169),
            fill=(120, 80, 60, 255),
        )
        softened = _soften_alpha_edges(source)
        values = {
            value
            for _, value in softened.getchannel("A").getcolors(maxcolors=100000)
        }
        self.assertTrue(any(0 < value < 255 for value in values))

    def test_learned_layout_model(self):
        from learned_layout import adaptive_palette, create_document, load_model

        model = load_model()
        self.assertEqual(model["trainedSamples"], 4)
        self.assertEqual(len(model["regions"]), 9)
        document = create_document(
            job_id="test",
            product_url="/generated/test/product.png",
            background_url="/generated/test/background.jpg",
            product_size=(600, 500),
            mean_rgb=(215, 95, 110),
            copy={
                "title": "Strawberry Danish",
                "subtitle": "草莓奶油丹麦",
                "sellingPoints": ["精选新鲜草莓", "层层起酥", "奶油香滑"],
            },
        )
        self.assertEqual(document["templateId"], "learned-bakery-editorial-v1")
        self.assertEqual(document["canvas"], {
            "width": 1080,
            "height": 1440,
            "backgroundImage": "/generated/test/background.jpg",
        })
        selling_points = [item for item in document["elements"] if item.get("role") == "sellingPoint"]
        self.assertEqual(len(selling_points), 3)
        self.assertNotIn("footer-values", {item["id"] for item in document["elements"]})
        self.assertIn("accent", adaptive_palette((215, 95, 110)))

    def test_retro_style_has_adaptive_palette_and_copy(self):
        from learned_layout import build_style_background, create_document, load_model_for

        document = create_document(
            "retro-job", "/product.png", "/background.jpg",
            product_size=(600, 500), mean_rgb=(30, 150, 220),
            copy={
                "subtitle": "开心果可颂", "title": "A CROISSANT",
                "slogan": "层层起酥 奶香浓郁", "feature": "无添加、真材实料",
                "sellingPoints": ["金黄酥脆", "黄油醇香", "轻盈多层"],
                "year": "2026", "badgeText": "VOL.09",
                "footer": "QUALITY INGREDIENTS · MADE WITH CARE",
            },
            style="retro",
        )
        self.assertEqual(document["templateId"], "retro-food-poster-v1")
        self.assertNotEqual(document["palette"]["accent"], "#c64c22")
        warm_document = create_document(
            "retro-warm", "/product.png", "/background.jpg",
            product_size=(600, 500), mean_rgb=(220, 110, 35),
            copy={"subtitle": "暖色商品", "title": "WARM PRODUCT"}, style="retro",
        )
        self.assertNotEqual(document["palette"]["accent"], warm_document["palette"]["accent"])
        self.assertEqual(document["productName"], "开心果可颂")
        self.assertTrue(any(item.get("id") == "feature-panel" for item in document["elements"]))
        year = next(item for item in document["elements"] if item.get("id") == "year")
        self.assertEqual(year["content"], "2026")
        self.assertFalse(any(item.get("id") == "issue" for item in document["elements"]))
        self.assertFalse(any(item.get("role") == "sellingPoint" for item in document["elements"]))
        from style_specs import STYLE_SPECS
        self.assertEqual(
            [field["key"] for field in STYLE_SPECS["retro"]["fields"]],
            ["subtitle", "title", "slogan", "feature", "footer"],
        )
        product_layer = next(item for item in document["elements"] if item.get("role") == "product")
        product_box = (product_layer["x"], product_layer["y"],
                       product_layer["x"] + product_layer["width"],
                       product_layer["y"] + product_layer["height"])
        for item in (layer for layer in document["elements"] if layer.get("type") == "text"):
            text_box = (item["x"], item["y"], item["x"] + item["width"], item["y"] + item["height"])
            overlaps = not (
                text_box[2] <= product_box[0] or text_box[0] >= product_box[2]
                or text_box[3] <= product_box[1] or text_box[1] >= product_box[3]
            )
            self.assertFalse(overlaps, f"文案 {item['id']} 不应覆盖商品")

        with tempfile.TemporaryDirectory() as temporary:
            product = Image.new("RGBA", (320, 180), (0, 0, 0, 0))
            product.paste((220, 140, 60, 255), (30, 30, 290, 150))
            background = Path(temporary) / "retro.jpg"
            build_style_background(
                background, document["palette"], product, load_model_for("retro"), style_key="retro",
            )
            self.assertTrue(background.is_file())
            rendered = Image.open(background)
            self.assertEqual(rendered.size, (1080, 1440))
            self.assertLess(rendered.getpixel((80, 100))[0], 160)

    def test_style2_fourth_variant_has_flipped_blurred_reflection(self):
        from learned_layout import create_document, load_models_for

        model = load_models_for("style2")[3]
        document = create_document(
            job_id="style2-reflection",
            product_url="/product.png",
            background_url="/background.jpg",
            product_size=(600, 800),
            mean_rgb=(150, 180, 180),
            copy={
                "name": "桌面式智能摄像设备",
                "slogan": "清晰稳定",
                "intro": "商品介绍。",
                "sellingPoints": ["广角", "智能", "稳定"],
            },
            style="style2",
            model=model,
            variant_index=3,
            variant_count=4,
        )
        reflection = next(
            item for item in document["elements"] if item["role"] == "product-reflection"
        )
        product = next(item for item in document["elements"] if item["role"] == "product")
        self.assertEqual(reflection["src"], "/product.png")
        self.assertTrue(reflection["flipX"])
        self.assertTrue(reflection["flipY"])
        self.assertLess(reflection["opacity"], 0.3)
        self.assertGreater(reflection["blur"], 0)
        self.assertLess(reflection["x"] + reflection["width"], document["canvas"]["width"] / 2)
        self.assertGreater(reflection["y"], document["canvas"]["height"] / 2)
        self.assertLess(reflection["zIndex"], product["zIndex"])

    def test_quality_evaluator_detects_overlap(self):
        document = {
            "canvas": {"width": 1080, "height": 1350},
            "elements": [
                {"type": "image", "role": "product", "x": 300, "y": 300, "width": 500, "height": 700},
                {"type": "text", "role": "title", "content": "测试标题", "x": 350, "y": 350,
                 "width": 300, "height": 100, "fontSize": 60},
            ],
        }
        result = evaluate_document(document)
        self.assertLess(result["scores"]["no_overlap"], 100)
        self.assertTrue(result["suggestions"])

    def test_quality_evaluator_detects_text_outside_own_box(self):
        document = {
            "canvas": {"width": 1080, "height": 1350},
            "elements": [{
                "type": "text",
                "role": "title",
                "content": "这是一段明显超过文本框容量的长文字",
                "x": 100,
                "y": 100,
                "width": 120,
                "height": 40,
                "fontSize": 80,
                "fontWeight": 700,
                "fontFamily": "sans",
                "lineHeight": 90,
            }],
        }
        result = evaluate_document(document)
        self.assertLess(result["scores"]["readability"], 100)
        self.assertTrue(any("JSON 文本框" in item for item in result["suggestions"]))

    def test_renderer_rotates_text_around_its_box_center(self):
        from api import _render

        def bounds_for(rotation):
            document = {
                "canvas": {
                    "width": 240,
                    "height": 240,
                    "backgroundColor": "#ffffff",
                },
                "elements": [{
                    "id": "rotated-title",
                    "type": "text",
                    "role": "title",
                    "content": "测试",
                    "x": 60,
                    "y": 100,
                    "width": 120,
                    "height": 40,
                    "fontSize": 32,
                    "fontWeight": 700,
                    "fontFamily": "sans",
                    "rotation": rotation,
                    "zIndex": 1,
                    "color": "#000000",
                    "textAlign": "left",
                    "verticalAlign": "top",
                    "lineHeight": 38,
                }],
            }
            image = _render(document).convert("RGB")
            points = [
                (x, y)
                for y in range(image.height)
                for x in range(image.width)
                if image.getpixel((x, y)) != (255, 255, 255)
            ]
            return (
                min(x for x, _ in points),
                min(y for _, y in points),
                max(x for x, _ in points),
                max(y for _, y in points),
            )

        horizontal = bounds_for(0)
        vertical = bounds_for(90)
        self.assertGreater(horizontal[2] - horizontal[0], horizontal[3] - horizontal[1])
        self.assertGreater(vertical[3] - vertical[1], vertical[2] - vertical[0])

    def test_renderer_does_not_clip_text_below_font_ascender_offset(self):
        from api import _render

        def bounds_for(height):
            document = {
                "canvas": {
                    "width": 900,
                    "height": 400,
                    "backgroundColor": "#ffffff",
                },
                "elements": [{
                    "id": "title",
                    "type": "text",
                    "role": "title",
                    "content": "春意绽放",
                    "x": 50,
                    "y": 20,
                    "width": 800,
                    "height": height,
                    "fontSize": 195,
                    "fontWeight": 700,
                    "fontFamily": "sans",
                    "rotation": 0,
                    "zIndex": 1,
                    "color": "#000000",
                    "textAlign": "left",
                    "verticalAlign": "top",
                    "lineHeight": 230,
                }],
            }
            image = _render(document).convert("RGB")
            points = [
                (x, y)
                for y in range(image.height)
                for x in range(image.width)
                if image.getpixel((x, y)) != (255, 255, 255)
            ]
            return (
                min(x for x, _ in points),
                min(y for _, y in points),
                max(x for x, _ in points),
                max(y for _, y in points),
            )

        self.assertEqual(bounds_for(206), bounds_for(300))

    def test_renderer_lays_out_vertical_subtitle_without_shrinking(self):
        from api import _render

        document = {
            "canvas": {"width": 240, "height": 520, "backgroundColor": "#ffffff"},
            "elements": [{
                "id": "vertical-subtitle",
                "type": "text",
                "role": "subtitle",
                "content": "上下左右",
                "x": 60,
                "y": 20,
                "width": 120,
                "height": 470,
                "fontSize": 80,
                "fontWeight": 700,
                "fontFamily": "sans",
                "rotation": 0,
                "zIndex": 1,
                "color": "#000000",
                "textAlign": "left",
                "verticalAlign": "top",
                "lineHeight": 96,
                "writingMode": "vertical",
                "preserveReferenceFontSize": True,
            }],
        }
        image = _render(document).convert("RGB")
        points = [
            (x, y)
            for y in range(image.height)
            for x in range(image.width)
            if image.getpixel((x, y)) != (255, 255, 255)
        ]
        width = max(x for x, _ in points) - min(x for x, _ in points)
        height = max(y for _, y in points) - min(y for _, y in points)
        self.assertGreater(height, width * 1.8)

    def test_renderer_rotates_image_around_its_box_center(self):
        from api import _render

        with tempfile.TemporaryDirectory() as temporary:
            asset = Path(temporary) / "rotated-product.png"
            Image.new("RGBA", (120, 40), (190, 55, 75, 255)).save(asset)

            def bounds_for(rotation):
                document = {
                    "canvas": {
                        "width": 240,
                        "height": 240,
                        "backgroundColor": "#ffffff",
                    },
                    "elements": [{
                        "id": "rotated-image",
                        "type": "image",
                        "role": "decoration",
                        "src": "/generated/rotated-product.png",
                        "x": 60,
                        "y": 100,
                        "width": 120,
                        "height": 40,
                        "rotation": rotation,
                        "opacity": 1,
                        "zIndex": 1,
                    }],
                }
                with patch("api._asset_path", return_value=asset):
                    image = _render(document).convert("RGB")
                points = [
                    (x, y)
                    for y in range(image.height)
                    for x in range(image.width)
                    if image.getpixel((x, y)) != (255, 255, 255)
                ]
                return (
                    min(x for x, _ in points),
                    min(y for _, y in points),
                    max(x for x, _ in points),
                    max(y for _, y in points),
                )

            horizontal = bounds_for(0)
            vertical = bounds_for(90)
            self.assertGreater(
                horizontal[2] - horizontal[0],
                horizontal[3] - horizontal[1],
            )
            self.assertGreater(
                vertical[3] - vertical[1],
                vertical[2] - vertical[0],
            )

    def test_renderer_applies_image_layer_crop(self):
        from api import _render

        with tempfile.TemporaryDirectory() as temporary:
            asset = Path(temporary) / "two-colors.png"
            source = Image.new("RGBA", (100, 100), (220, 40, 40, 255))
            ImageDraw.Draw(source).rectangle((50, 0, 99, 99), fill=(30, 80, 210, 255))
            source.save(asset)
            document = {
                "canvas": {"width": 100, "height": 100, "backgroundColor": "#ffffff"},
                "elements": [{
                    "id": "cropped",
                    "type": "image",
                    "role": "decoration",
                    "src": "/generated/two-colors.png",
                    "x": 0,
                    "y": 0,
                    "width": 100,
                    "height": 100,
                    "crop": {"x": 0.5, "y": 0, "width": 0.5, "height": 1},
                    "rotation": 0,
                    "opacity": 1,
                    "zIndex": 1,
                }],
            }
            with patch("api._asset_path", return_value=asset):
                image = _render(document).convert("RGB")
            red, green, blue = image.getpixel((50, 50))
            self.assertGreater(blue, red)
            self.assertGreater(blue, green)

    def test_poster_design_template_adapter(self):
        converted = normalize_template({
            "page": {"width": 1080, "height": 1350, "backgroundColor": "#ffffff"},
            "widgets": [{
                "uuid": "headline", "type": "w-text", "text": "新品上市",
                "left": 80, "top": 90, "width": 500, "height": 100,
                "fontSize": 72, "color": "#222222",
            }],
        })
        self.assertEqual(converted["canvas"]["width"], 1080)
        self.assertEqual(converted["elements"][0]["content"], "新品上市")
        self.assertEqual(converted["elements"][0]["id"], "headline")

    def test_poster_design_legacy_array(self):
        converted = normalize_template([{
            "global": {"width": 600, "height": 800, "backgroundColor": "#eeeeee"},
            "layers": [{"uuid": "photo", "type": "w-image", "imgUrl": "/generated/a.png",
                        "left": 10, "top": 20, "width": 300, "height": 500}],
        }])
        self.assertEqual(converted["canvas"]["height"], 800)
        self.assertEqual(converted["elements"][0]["src"], "/generated/a.png")

    def test_bundled_poster_design_template_can_be_loaded(self):
        if not available():
            self.skipTest("poster-design 源码尚未放入 vendor 目录")
        templates = list_templates()
        self.assertTrue(any(item["id"] == 1011 for item in templates))
        converted = normalize_template(load_template(1011))
        self.assertEqual(converted["canvas"]["width"], 750)
        self.assertTrue(converted["canvas"]["backgroundImage"].startswith("/poster-design-static/"))
        self.assertGreater(len(converted["elements"]), 10)


if __name__ == "__main__":
    unittest.main()
