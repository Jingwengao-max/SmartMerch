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

TITLE_ROLES = frozenset({"title", "heroTitle", "name"})

BODY_FONT_BY_GROUP = {
    "minimal": "sans",
    "luxury": "serif",
    "chinese": "wenkai",
    "tech": "clear_gothic",
    "formal": "neo_xihei",
}

FONT_STYLE_TRAITS: dict[str, frozenset[str]] = {
    "sans": frozenset({"minimal", "modern", "clean", "neutral"}),
    "neo_zhisong": frozenset({"minimal", "modern", "refined", "editorial"}),
    "wenkai": frozenset({"minimal", "humanist", "warm", "literary", "chinese"}),
    "heart_serif": frozenset({"luxury", "ornamental", "editorial", "refined"}),
    "xiaowei": frozenset({"luxury", "editorial", "refined", "minimal"}),
    "qingke": frozenset({"luxury", "ornamental", "retro", "display"}),
    "brush": frozenset({"chinese", "traditional", "calligraphic", "expressive"}),
    "hand": frozenset({"chinese", "handwritten", "humanist", "expressive"}),
    "liu_jian_mao_cao": frozenset({"chinese", "traditional", "calligraphic", "expressive"}),
    "smiley": frozenset({"tech", "modern", "display", "expressive", "condensed"}),
    "clear_gothic": frozenset({"tech", "modern", "clean", "neutral"}),
    "gothic_975": frozenset({"tech", "modern", "condensed", "strong"}),
    "serif": frozenset({"formal", "classic", "editorial", "refined"}),
    "neo_xihei": frozenset({"formal", "business", "modern", "clean"}),
    "zhen_kai": frozenset({"formal", "classic", "chinese", "calligraphic"}),
    "kuaile": frozenset({"playful", "friendly", "display", "ornamental"}),
    "zhi_mang_xing": frozenset({"chinese", "handwritten", "expressive", "literary"}),
}

TRAIT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "minimal": ("极简", "简约", "留白", "克制", "干净", "简洁", "轻盈"),
    "luxury": ("奢华", "华丽", "精致", "轻奢", "高级", "香水", "珠宝", "礼盒"),
    "chinese": ("中国风", "国潮", "东方", "传统", "水墨", "非遗", "中秋", "春节", "茶礼"),
    "tech": ("科技", "智能", "数码", "未来", "机械", "电子", "设备", "摄像", "手机"),
    "formal": ("正式", "商务", "企业", "金融", "医疗", "政务", "学术", "专业"),
    "editorial": ("杂志", "编辑", "报刊", "排版", "时尚"),
    "ornamental": ("装饰", "繁复", "复古", "花哨", "庆祝"),
    "humanist": ("温暖", "亲和", "人文", "生活", "自然", "手作"),
    "playful": ("活泼", "可爱", "轻松", "潮流", "趣味"),
    "calligraphic": ("书法", "毛笔", "楷书", "行书", "草书"),
    "handwritten": ("手写", "随手", "签名"),
    "condensed": ("紧凑", "窄体", "速度"),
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


def inferred_style_traits(
    style: dict[str, Any],
    product_title: str,
    reference_font_id: str = "",
) -> list[str]:
    """Extract a small, deterministic style vector for typography ranking."""
    semantic = _semantic_text(style, product_title)
    traits = set()
    for trait, keywords in TRAIT_KEYWORDS.items():
        if any(keyword.lower() in semantic for keyword in keywords):
            traits.add(trait)
    group, _, _ = choose_title_font_group(
        style,
        product_title,
        reference_font_id,
    )
    traits.add(group)
    return sorted(traits)


def score_title_font(
    font_id: str,
    style: dict[str, Any],
    product_title: str,
    reference_font_id: str = "",
) -> dict[str, Any]:
    """Score font style independently from its eventual rendered size."""
    group, candidates, _ = choose_title_font_group(
        style,
        product_title,
        reference_font_id,
    )
    traits = inferred_style_traits(style, product_title, reference_font_id)
    wanted = set(traits)
    font_traits = set(FONT_STYLE_TRAITS.get(font_id, ()))
    matched = sorted(wanted & font_traits)
    coverage = len(matched) / max(1, min(4, len(wanted)))
    group_bonus = 1.0 if font_id in candidates else 0.0
    order_bonus = (
        1.0 - candidates.index(font_id) / max(1, len(candidates))
        if font_id in candidates
        else 0.0
    )
    score = coverage * 0.72 + group_bonus * 0.2 + order_bonus * 0.08
    return {
        "fontId": font_id,
        "group": group,
        "styleScore": round(score, 6),
        "matchedTraits": matched,
        "requiredTraits": traits,
    }


def choose_body_font(
    style: dict[str, Any],
    product_title: str,
    reference_font_id: str = "",
) -> dict[str, Any]:
    """Choose one readable font for every non-title text layer."""
    explicit = str(style.get("bodyFontId", "")).strip()
    if explicit in FONT_CATALOG:
        return {
            "fontId": explicit,
            "group": "explicit",
            "mode": "template",
            "reason": "模板显式指定正文字体",
        }
    group, _, trace = choose_title_font_group(
        style,
        product_title,
        reference_font_id,
    )
    font_id = BODY_FONT_BY_GROUP[group]
    return {
        "fontId": font_id,
        "group": group,
        "mode": "auto",
        "reason": "标题决定风格，非标题文字统一使用可读性配套字体",
        "groups": trace,
    }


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
