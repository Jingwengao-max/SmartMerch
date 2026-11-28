# SmartMerch 透明素材库

这里保存生成商品海报时可自动检索的透明 PNG 元素。素材只在生成新作品时使用，
参考海报原图本身不会作为模板背景或素材被复用。

## 当前来源

- 52 张真实物品/花材照片抠图，原始照片为 CC0 或 Public Domain Mark。
- 图片通过 Openverse 检索，使用本地 `rembg` 的 `u2netp` 模型去背。
- 原始页面、作者、许可证和 Openverse 编号保存在 `real/catalog.json`。
- 8 个由 SmartMerch 程序生成的基础几何装饰。

摄影素材按食品、饮品、购物、数码、家居、自然、节庆分类，并通过
`real/catalog.json` 中的 `kind` 区分 `item`（物品素材）和 `decoration`（装饰素材）。
目录中不再包含 Fluent Emoji 或其他表情包素材。
当前素材总览见 `docs/real-assets-contact-sheet.jpg`。

## 使用方式

这些文件保留为可浏览、可人工挑选的参考素材，不参与动态模板的自动选材。
动态模板会直接根据原海报提示词、商品文案、槽位尺寸和视觉关系生成装饰；
每个装饰框都必须产生素材，生成不可用时使用程序化装饰。

## 扩充素材

运行 `backend/scripts/import_real_assets.py` 可继续从 Openverse 检索 CC0/PDM 摄影照片、
自动去背并补齐目录。脚本会过滤插画、矢量图、人物场景和主体占比异常的候选。
接入其他素材库时必须同时保留来源、许可证和标签信息，并确认允许商业使用。
