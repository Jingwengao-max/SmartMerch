"""Choose a title-font candidate group from template and product semantics."""

from __future__ import annotations

from typing import Any

from font_catalog import FONT_CATALOG


TITLE_FONT_GROUPS: dict[str, list[str]] = {
    "minimal": ["sans", "neo_zhisong", "wenkai"],
    "luxury": ["heart_serif", "xiaowei", "qingke"],
    "chinese": ["brush", "hand", "liu_jian_mao_cao"],
    "tech": ["smiley", "clear_gothic", "gothic_975"],
    "formal": ["serif", "neo_xihei", "zhen_kai"],
}

GROUP_KEYWORDS: dict[str, tuple[str, ...]] = {
    "minimal": (
        "极简", "留白", "克制", "现代", "干净", "简约", "清新", "自然",
        "简洁", "轻盈", "生活",
    ),
    "luxury": (
        "奢华", "华丽", "精致", "轻奢", "高级美妆", "珠宝", "香水",
        "美妆", "彩妆", "金色", "礼盒", "浪漫", "优雅", "丝绒",
    ),
    "chinese": (
        "中国风", "国潮", "东方", "传统", "水墨", "非遗", "古风",
        "中秋", "春节", "端午", "茶礼", "禅意",
    ),
    "tech": (
        "科技", "智能", "数码", "未来", "赛博", "电子", "电脑",
        "手机", "相机", "摄像", "设备", "极客",
    ),
    "formal": (
        "正式", "商务", "企业", "金融", "医疗", "政务", "教育",
        "学术", "专业", "机构", "报告",
    ),
}


def _semantic_text(style: dict[str, Any], product_title: str) -> str:
    adjectives = style.get("adjectives")
    if not isinstance(adjectives, list):
        adjectives = []
    return " ".join([
        product_title,
        str(style.get("category", "")),
        str(style.get("tone", "")),
        *[str(item) for item in adjectives],
    ]).lower()


def choose_title_font_group(
    style: dict[str, Any],
    product_title: str,
    reference_font_id: str = "",
) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Return the best style group, candidate IDs, and scoring trace."""
    semantic = _semantic_text(style, product_title)
    scores = {group: 0 for group in TITLE_FONT_GROUPS}
    for group, keywords in GROUP_KEYWORDS.items():
        for keyword in keywords:
            if keyword.lower() in semantic:
                scores[group] += 2
    for group, font_ids in TITLE_FONT_GROUPS.items():
        if reference_font_id in font_ids:
            scores[group] += 1
    group = max(
        TITLE_FONT_GROUPS,
        key=lambda item: (scores[item], -list(TITLE_FONT_GROUPS).index(item)),
    )
    if max(scores.values(), default=0) == 0:
        group = "minimal"
    trace = [
        {
            "group": item,
            "score": scores[item],
            "candidates": TITLE_FONT_GROUPS[item],
        }
        for item in TITLE_FONT_GROUPS
    ]
    return group, list(TITLE_FONT_GROUPS[group]), trace


def public_title_font_groups() -> dict[str, list[dict[str, str]]]:
    """Catalog metadata for diagnostics and future editor controls."""
    return {
        group: [
            {
                "id": font_id,
                "label": str(FONT_CATALOG[font_id]["label"]),
            }
            for font_id in font_ids
        ]
        for group, font_ids in TITLE_FONT_GROUPS.items()
    }
