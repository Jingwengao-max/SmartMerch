"""Import license-safe CC0/PDM product photos and turn them into PNG cutouts.

Photos are discovered through Openverse and processed locally with rembg. The
catalog keeps the original landing page, license, and author metadata.
"""

from __future__ import annotations

import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import requests
from PIL import Image
from rembg import new_session, remove


ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "decorations" / "real"
CATALOG = TARGET / "catalog.json"
OPENVERSE = "https://api.openverse.org/v1/images/"
USER_AGENT = "SmartMerch-asset-importer/1.0"

QUERIES = [
    ("red apple product", "红苹果", "食品", ["苹果", "水果", "新鲜"]),
    ("banana product", "香蕉", "食品", ["香蕉", "水果", "黄色"]),
    ("orange fruit product", "橙子", "食品", ["橙子", "柑橘", "水果"]),
    ("strawberry product", "草莓", "食品", ["草莓", "莓果", "甜点"]),
    ("avocado product", "牛油果", "食品", ["牛油果", "健康", "轻食"]),
    ("croissant product", "可颂", "食品", ["可颂", "面包", "烘焙"]),
    ("bread loaf product", "面包", "食品", ["面包", "烘焙", "早餐"]),
    ("birthday cake product", "蛋糕", "食品", ["蛋糕", "生日", "庆祝"]),
    ("cupcake product", "纸杯蛋糕", "食品", ["纸杯蛋糕", "甜点", "烘焙"]),
    ("donut product", "甜甜圈", "食品", ["甜甜圈", "甜点", "零食"]),
    ("chocolate product", "巧克力", "食品", ["巧克力", "甜食", "礼物"]),
    ("coffee beans product", "咖啡豆", "食品", ["咖啡豆", "咖啡", "烘焙"]),
    ("macaron product", "马卡龙", "食品", ["马卡龙", "甜点", "法式"]),
    ("cheese product", "奶酪", "食品", ["奶酪", "乳制品", "料理"]),
    ("coffee cup product", "咖啡杯", "饮品", ["咖啡", "杯子", "热饮"]),
    ("tea cup product", "茶杯", "饮品", ["茶", "茶杯", "热饮"]),
    ("water bottle product", "水瓶", "饮品", ["水瓶", "饮水", "运动"]),
    ("soda can product", "汽水罐", "饮品", ["汽水", "饮料", "罐装"]),
    ("juice glass product", "果汁", "饮品", ["果汁", "饮品", "清爽"]),
    ("wine bottle product", "葡萄酒", "饮品", ["葡萄酒", "酒类", "聚会"]),
    ("cocktail glass product", "鸡尾酒", "饮品", ["鸡尾酒", "酒类", "派对"]),
    ("bubble tea product", "珍珠奶茶", "饮品", ["奶茶", "饮品", "珍珠"]),
    ("sneaker product", "运动鞋", "购物", ["运动鞋", "鞋", "时尚"]),
    ("leather handbag product", "手提包", "购物", ["手提包", "包袋", "时尚"]),
    ("sunglasses product", "太阳镜", "购物", ["太阳镜", "眼镜", "时尚"]),
    ("wristwatch product", "手表", "购物", ["手表", "腕表", "配饰"]),
    ("perfume bottle product", "香水", "购物", ["香水", "香氛", "美妆"]),
    ("lipstick product", "口红", "购物", ["口红", "美妆", "彩妆"]),
    ("cosmetic bottle product", "护肤品", "购物", ["护肤", "美妆", "瓶子"]),
    ("backpack product", "背包", "购物", ["背包", "箱包", "出行"]),
    ("shopping bag product", "购物袋", "购物", ["购物袋", "购物", "零售"]),
    ("gift box product", "礼物盒", "节庆", ["礼物", "礼盒", "庆祝"]),
    ("headphones product", "耳机", "数码", ["耳机", "音频", "科技"]),
    ("camera product", "相机", "数码", ["相机", "摄影", "数码", "摄像", "镜头", "视觉设备"]),
    ("smartphone product", "手机", "数码", ["手机", "通信", "智能"]),
    ("laptop product", "笔记本电脑", "数码", ["电脑", "办公", "科技"]),
    ("keyboard product", "键盘", "数码", ["键盘", "电脑", "办公"]),
    ("computer mouse product", "鼠标", "数码", ["鼠标", "电脑", "办公"]),
    ("smartwatch product", "智能手表", "数码", ["智能手表", "穿戴", "科技"]),
    ("speaker product", "音箱", "数码", ["音箱", "音频", "音乐"]),
    ("microphone product", "麦克风", "数码", ["麦克风", "音频", "录制"]),
    ("game controller product", "游戏手柄", "数码", ["游戏", "手柄", "娱乐"]),
    ("desk chair product", "椅子", "家居", ["椅子", "家具", "办公"]),
    ("table lamp product", "台灯", "家居", ["台灯", "照明", "家居"]),
    ("sofa product", "沙发", "家居", ["沙发", "客厅", "家具"]),
    ("potted plant product", "盆栽", "家居", ["盆栽", "植物", "家居"]),
    ("candle product", "香薰蜡烛", "家居", ["蜡烛", "香薰", "温暖"]),
    ("ceramic vase product", "花瓶", "家居", ["花瓶", "陶瓷", "家居"]),
    ("coffee mug product", "马克杯", "家居", ["马克杯", "杯子", "咖啡"]),
    ("cushion product", "抱枕", "家居", ["抱枕", "软装", "家居"]),
    ("picture frame product", "相框", "家居", ["相框", "装饰画", "家居"]),
    ("table clock product", "时钟", "家居", ["时钟", "时间", "家居"]),
    ("red rose flower", "玫瑰", "自然", ["玫瑰", "花", "浪漫"]),
    ("sunflower flower", "向日葵", "自然", ["向日葵", "花", "阳光"]),
    ("green leaf isolated", "叶子", "自然", ["叶子", "植物", "自然"]),
    ("pine cone isolated", "松果", "自然", ["松果", "森林", "自然"]),
    ("seashell isolated", "贝壳", "自然", ["贝壳", "海洋", "夏日"]),
    ("feather isolated", "羽毛", "自然", ["羽毛", "轻盈", "自然"]),
    ("dried flowers bouquet", "干花花束", "自然", ["花束", "干花", "自然"]),
    ("party balloon product", "气球", "节庆", ["气球", "派对", "庆祝"]),
    ("ribbon bow product", "丝带蝴蝶结", "节庆", ["丝带", "蝴蝶结", "礼物"]),
    ("party hat product", "派对帽", "节庆", ["派对", "帽子", "庆祝"]),
    ("champagne bottle product", "香槟", "节庆", ["香槟", "庆祝", "聚会"]),
    ("teddy bear product", "泰迪熊", "家居", ["玩具", "礼物", "可爱"]),
]

BLOCKED_TITLE_WORDS = {
    "illustration", "drawing", "clipart", "vector", "cartoon", "painting",
    "sketch", "logo", "icon", "poster", "book", "document", "person",
    "woman", "man", "people", "family", "hand", "store", "building",
    "street", "landscape", "museum", "statue", "sculpture",
}


def _slug(value: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", value.lower())).strip("_")


def _visible_ratio(image: Image.Image) -> float:
    alpha = image.getchannel("A")
    visible = sum(1 for value in alpha.get_flattened_data() if value > 16)
    return visible / max(1, image.width * image.height)


def _crop_to_subject(image: Image.Image) -> Image.Image | None:
    bbox = image.getchannel("A").getbbox()
    if not bbox:
        return None
    width, height = image.size
    pad = max(8, round(min(width, height) * 0.02))
    left = max(0, bbox[0] - pad)
    top = max(0, bbox[1] - pad)
    right = min(width, bbox[2] + pad)
    bottom = min(height, bbox[3] + pad)
    cropped = image.crop((left, top, right, bottom))
    cropped.thumbnail((900, 900), Image.Resampling.LANCZOS)
    return cropped


def _accepted(image: Image.Image) -> bool:
    if image.width < 180 or image.height < 180:
        return False
    ratio = _visible_ratio(image)
    if ratio < 0.025 or ratio > 0.82:
        return False
    aspect = image.width / max(1, image.height)
    return 0.18 <= aspect <= 5.5


def _search(query: str) -> list[dict[str, Any]]:
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            response = requests.get(
                OPENVERSE,
                params={
                    "q": query,
                    "license": "cc0,pdm",
                    "page_size": 20,
                },
                headers={"User-Agent": USER_AGENT},
                timeout=40,
            )
            response.raise_for_status()
            return response.json().get("results", [])
        except (requests.ConnectionError, requests.Timeout) as error:
            last_error = error
            time.sleep(1.5 * (attempt + 1))
    raise last_error or RuntimeError("Openverse 请求失败。")


def _download(result: dict[str, Any]) -> Image.Image:
    url = str(result.get("thumbnail") or result.get("url") or "")
    if not url:
        raise ValueError("素材没有可下载地址。")
    response = requests.get(
        url,
        headers={"User-Agent": USER_AGENT},
        timeout=45,
    )
    response.raise_for_status()
    image = Image.open(io.BytesIO(response.content)).convert("RGB")
    image.thumbnail((1000, 1000), Image.Resampling.LANCZOS)
    return image


def _load_catalog() -> list[dict[str, Any]]:
    if not CATALOG.is_file():
        return []
    try:
        payload = json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [item for item in payload if isinstance(item, dict)]


def _save_catalog(items: list[dict[str, Any]]) -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    CATALOG.write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    catalog = _load_catalog()
    imported_ids = {
        str(item.get("openverseId", ""))
        for item in catalog
        if item.get("openverseId")
    }
    existing_queries = {
        str(item.get("query", ""))
        for item in catalog
        if item.get("query")
    }
    session = new_session("u2netp")
    failures = []
    pending = [
        entry for entry in QUERIES
        if entry[0] not in existing_queries
    ]
    search_results: dict[str, list[dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {
            executor.submit(_search, query): query
            for query, _, _, _ in pending
        }
        for future in as_completed(futures):
            query = futures[future]
            try:
                search_results[query] = future.result()
            except Exception as error:
                failures.append({"query": query, "error": f"search: {error}"})

    for index, (query, name, category, tags) in enumerate(QUERIES, start=1):
        if query in existing_queries:
            continue
        print(f"[{index}/{len(QUERIES)}] {query}", flush=True)
        results = search_results.get(query, [])
        if not results:
            continue
        accepted = False
        for result in results:
            result_id = str(result.get("id", ""))
            title = str(result.get("title", ""))
            if not result_id or result_id in imported_ids:
                continue
            if str(result.get("license", "")).lower() not in {"cc0", "pdm"}:
                continue
            if any(word in title.lower() for word in BLOCKED_TITLE_WORDS):
                continue
            try:
                source = _download(result)
                cutout = remove(source, session=session)
                cutout = _crop_to_subject(cutout)
                if cutout is None or not _accepted(cutout):
                    continue
            except Exception as error:
                failures.append({"query": query, "error": f"asset: {error}"})
                continue
            serial = len(catalog) + 1
            while True:
                asset_id = f"photo_{_slug(query)}_{serial:03d}"
                filename = f"{asset_id}.png"
                if not (TARGET / filename).exists():
                    break
                serial += 1
            cutout.save(TARGET / filename, optimize=True)
            catalog.append({
                "id": asset_id,
                "openverseId": result_id,
                "query": query,
                "name": name,
                "category": category,
                "kind": "item" if category not in {"自然", "节庆"} else "decoration",
                "tags": list(dict.fromkeys([
                    name,
                    query,
                    *[str(tag) for tag in tags],
                ])),
                "src": f"/decorations/real/{filename}",
                "license": str(result.get("license", "")).upper(),
                "licenseUrl": str(result.get("license_url", "")),
                "creator": str(result.get("creator", "")),
                "source": "Openverse",
                "sourceTitle": str(result.get("title", "")),
                "sourceUrl": str(result.get("foreign_landing_url", "")),
                "originalUrl": str(result.get("url", "")),
                "processing": "rembg-u2netp",
            })
            imported_ids.add(result_id)
            existing_queries.add(query)
            _save_catalog(catalog)
            accepted = True
            print(f"  -> {filename}", flush=True)
            break
        if not accepted:
            failures.append({"query": query, "error": "no accepted photo"})
        time.sleep(0.4)

    _save_catalog(catalog)
    print(f"imported={len(catalog)} failures={len(failures)}")
    for failure in failures:
        print(f"FAILED {failure['query']}: {failure['error']}")


if __name__ == "__main__":
    main()
