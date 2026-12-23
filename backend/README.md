# AI商品海报工作室

SmartMerch 的海报生成后端，实现“商品照片 → 自动抠图 → 参考样式学习 → 自适应排版 → 分层编辑 → 高清导出”闭环。

## 当前功能

- 上传 PNG、JPG、WEBP 商品照片
- 普通照片优先做纯色底键控，复杂背景通过 rembg + BiRefNet Lite 自动抠图，透明 PNG 直接使用
- 分析商品长宽比、形态、平均色和亮度
- 从 4 张参考海报的区域标注中训练小样本版式先验
- 根据新商品的长宽比与主色自动调整商品尺寸、强调色和柔和背景色
- 根据商品抠图轮廓自动生成同色简笔画装饰
- 参考海报可编译成动态模板，生成时只复用版式、样式、字段和纯色背景
- 使用 52 张 CC0/公有领域真实物品和花材照片抠图做本地语义检索和自动布点
- 生成超大标题、中央商品、NEW 徽章、最多三条卖点和波浪底栏等可编辑图层
- 后端按 1080×1440（3:4）输出高清 PNG
- 编辑器预览与 PNG 导出共用 17 套中英文字体，可逐图层切换

## 一键启动

在项目文件夹中打开 PowerShell：

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

也可以分开执行：

```powershell
py -m pip install -r requirements.txt
py -m uvicorn api:app --host 127.0.0.1 --port 8000 --reload
```

接口文档打开 `http://127.0.0.1:8000/docs`。前后端字段见 `API_CONTRACT.md`。

首次处理普通照片时，rembg可能需要下载抠图模型。透明PNG不需要下载模型。

### 抠图模型与对比

商品和装饰默认使用 Docker 镜像已预装的 `isnet-general-use`。
装饰模型加载失败后，同一进程会复用成功加载的备用模型，直到配置变更或进程重启。

```text
PRODUCT_CUTOUT_MODEL=isnet-general-use
DECORATION_REMBG_MODEL=isnet-general-use
PRODUCT_ALPHA_MATTING=off
DECORATION_ALPHA_MATTING=auto
DECORATION_GENERATION_WORKERS=5
PRODUCT_VITMATTE=0
DECORATION_VITMATTE=0
```

商品质量优先时可将模型改为 `birefnet-general`，并把 `PRODUCT_ALPHA_MATTING`
设为 `always`。`bria-rmbg` 对应 RMBG-2.0，
仅适合在确认其非商业许可要求后用于测试。

商品 alpha matting 默认关闭，只做一次模型推理和快速边缘羽化。当前
Python 3.14 环境下 Numba JIT 不可用，二次 matting 会让上传等待超过一分钟。
需要处理玻璃、发丝等极端边缘时再设为 `always`，或使用界面里的手动修整笔刷。
已经带有可信半透明 alpha 的 PNG 会直接复用原透明度，不再执行 rembg，避免
玻璃类商品被二次抠图切掉内部区域并显著缩短等待时间。
对透明玻璃、发丝等极端边缘可进一步将 `PRODUCT_VITMATTE` 或
`DECORATION_VITMATTE` 设为 `1`，但模型首次下载和单次推理都会明显更慢。

准备一组铁丝、镂空、透明边缘和小物件图片后运行：

```powershell
py scripts/benchmark_cutout_models.py --input D:\cutout-samples --output D:\cutout-benchmark
```

输出包含每个模型的透明 PNG、耗时/透明度指标和逐图对比图。

## 动态模板与素材库

参考海报解析后只保存结构化模板。模板背景保存为一个可手动校正的纯色，
不会再使用原海报图片。动态模板的文案字段接入同一套视觉模型，生成作品时按字段生成候选文案。

真实照片抠图位于 `decorations/real/`，原始来源和许可证记录在同目录 `catalog.json`。
当前覆盖食品、饮品、购物、数码、家居、自然和节庆，并区分物品与装饰。
素材来源和许可证见 `decorations/README.md`。

系统直接根据原海报提示词、当前商品文案、
模板配色、装饰位置/主次和 JSON 框像素尺寸生成素材；本地检索不参与自动生成。
生成接口未配置、生成失败或输出验收失败时，该装饰槽位直接留空，不插入程序化占位图。
规划阶段禁止任意两个可见主体重合超过较小物体的 50%；规划格式或 id 不完整时
最多重新规划两次。语言模型复核可通过 `DECORATION_PLAN_REVIEW=1` 开启，默认关闭。
规划会优先生成多样化的装饰题材，并结合商品语义、槽位空间、信息主次和相邻元素
搭配关系选择具体物体。
生成图按槽位宽高比 `contain`，不会拉伸变形。
动态模板生成使用异步任务和逐项进度；装饰槽默认并行生成 5 个，可通过
`DECORATION_GENERATION_WORKERS` 调整，建议不要超过图片接口允许的并发数。
百炼 Qwen Image 可设置 `AI_IMAGE_API_FORMAT=dashscope`；其他兼容
`/images/generations` 的服务使用 `openai`。

文字解析会把 `fontSize` 按原画布像素保存为 `referenceFontSize`。实例化时优先沿用原字号；
只有新文案在 JSON 框内放不下时才逐级缩小，并同步缩放行高和字间距，不会因文案变化擅自放大字号。

自动字体推荐目前只作用于主标题。系统根据模板风格、商品标题和语气，从极简、奢华、
中国风、科技、正式五组中选择候选组；再用最终标题和真实标题框逐字体排版，选择有效字号
保留最多的一款。其他文字继续沿用模板字体。用户手动选字体后会记录
`fontSelection=manual`，自动推荐不再覆盖。

商品图优先按原 JSON 框严格 `contain`。如果商品与框的宽高比差异导致非透明面积小于原框
`2/3`，则保持商品比例放大到接近原框面积但不超过；水平居中、底边与原框底边对齐，
最后再限制在画布范围内。商品图层会记录 `productLayout: strict | area-adapted`。

## AI商品识别与文案

页面既支持手动填写，也通过同一个 AI 模型提供两项能力：“生成英文名”仅接收中文商品名并返回英文标题，不上传图片；“AI 推荐”分析商品图，生成卖点、底部口号等候选文案。所有结果仍可人工修改，每组候选支持按意见重写。未配置接口时使用安全的本地通用建议，不会假装识别商品。

配置支持图片输入的OpenAI兼容接口：

```powershell
$env:AI_API_URL="https://你的服务地址/v1/chat/completions"
$env:AI_API_KEY="你的密钥"
$env:AI_MODEL="你的视觉模型名称"
py -m uvicorn api:app --host 127.0.0.1 --port 8000
```

密钥仅从环境变量读取，不会写入项目文件。模型被要求不得虚构品牌、容量、材质、价格、保温时长和产品功效，生成结果仍需人工核对。

国内课程项目优先推荐阿里云百炼 `qwen3-vl-plus`：中文商品识别、图片输入和OpenAI兼容接口都与本项目匹配。代码默认模型已经设置为该名称。配置示例：

```powershell
$env:AI_API_URL="https://你的WorkspaceId.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"
$env:AI_API_KEY="你的百炼API Key"
$env:AI_MODEL="qwen3-vl-plus"
$env:AI_TEXT_MODEL="deepseek-v4.1-flash-1017"
```

`AI_TEXT_MODEL` 专门负责装饰规划，默认使用
`deepseek-v4.1-flash-1017`；商品图解析、文案视觉识别和装饰语义验收仍使用
`AI_MODEL=qwen3-vl-plus`。

也可以换成任何支持 `chat/completions`、Base64图片和JSON输出的视觉模型。

## 训练参考版式

当前训练集位于 `training/reference_posters/`，区域与配色标注位于 `training/layout_annotations.json`。四张样本不足以可靠微调扩散模型，因此当前采用可解释的小样本统计模型：训练脚本学习各版式区域的归一化坐标和配色角色，输出 `models/bakery_editorial_layout.json`。

### 重新训练现有版式

```powershell
cd backend
py train_layout_model.py
```

增加参考海报时，将图片放入 `training/reference_posters/`，并在标注文件中增加同名样本及 9 个区域。
重新运行训练脚本即可更新模型，无需修改生成代码。

### 多版式（风格）

风格到模型文件的映射集中在 `learned_layout.STYLE_MODELS`（一个风格可以有多套版式）：

```text
editorial -> [models/bakery_editorial_layout.json]        （4 张参考海报训练）
minimal   -> [models/minimal_layout.json]                 （手工版式占位）
style2    -> [models/style2_layout_1.json, ..._4.json]    （每张参考图一套版式）
```

新增一个版式的最小流程：

1. 把参考海报放进 `training/reference_posters/`，在
   `training/layout_annotations_<style>.json` 里标注该风格需要的区域：
   `heroTitle / cnTitle / product / launch / badge / footer / leftCallout / leftDetail / rightDetail`，
   或风格自定义的 `name / point1..3 / slogan / intro`，坐标为归一化的 `[x, y, 宽, 高]`。
2. 训练并输出模型：

   ```powershell
   py train_layout_model.py --input training/layout_annotations_xxx.json `
     --output models/xxx_layout.json --style-name xxx --paper "#faf5ed"
   ```

   若每张参考图的排版都不同，加 `--split`，会为每张图各训练一套版式：

   ```powershell
   py train_layout_model.py --input training/layout_annotations_style2.json `
     --output models/style2_layout.json --style-name style2 --split
   ```

   标注文件里可选的 `style` 字段可控制 `organicBackdrop`、`footerScallop`、
   `oversizedHeadline`、`badgeShape`、`productDoodle`。
3. 在 `learned_layout.STYLE_MODELS` 登记 `"xxx": ["xxx_layout_1.json", ...]`。
4. 在前端 `src/composables/useStudio.ts` 的 `styles` 数组把该项设为 `available: true`。

接口层会校验风格名，未知风格返回 400，不会静默回退到默认版式。

## SmartMerch 集成

SmartMerch 前端使用 `image、name、feature、selling_points、footer、launch_text、badge_text`。`selling_points` 最多包含 3 条，后端按实际数量动态分配版面位置。视觉模型只返回文案建议，用户在生成前和图层编辑阶段都可以修改；生成接口同时保留旧版 `title、subtitle、style、left_detail、right_detail` 字段以兼容旧调用方。`/api/cutout` 供上传步骤执行抠图，Vite 默认开发地址已加入跨域白名单。

运行时图片、反馈数据、模型缓存以及 `vendor/poster-design` 第三方源码不会进入仓库。

## 目录说明

```text
poster_project/
├── api.py                   Web API与高清渲染
├── learned_layout.py        学习版式的实例化与自适应配色
├── train_layout_model.py    小样本版式训练脚本
├── models/                  训练后的版式模型
├── training/                参考海报与区域标注
├── decorations/             透明 PNG 素材库、目录和许可证
├── decoration_catalog.py    素材检索与安全布点
├── layout_engine.py         共用画布、字体与商品特征提取
├── quality_evaluator.py     可选的海报质量实验接口
├── main.py                  原命令行生成程序
├── record_feedback.py       原命令行反馈记录
├── templates/               旧版模板（仅保留兼容，不再用于主生成接口）
├── API_CONTRACT.md          SmartMerch 前后端字段约定
├── .env.example             环境变量示例，不包含真实密钥
├── generated/               Web生成文件（运行后创建）
├── data/                    用户选择记录
└── output/                  原命令行输出
```

## 运行测试

```powershell
py -m unittest -v
```

## 与 poster-design 的关系

当前编辑器参考 poster-design 的核心交互，实现了分层画布、拖动、缩放控制点、图层面板、删除、撤销/重做、属性编辑和服务端出图。主生成链路只输出一套学习版式，不在前端展示实验评分。

poster-design 是可选本地模板源，源码放在 `vendor/poster-design` 时后端可读取其种子模板库。该目录默认不上传；若未来分发或部署其代码，需要遵守 AGPL-3.0-or-later 许可证。

## 安全提示

宣传文案必须来自真实商品资料。不要让系统自动虚构容量、材质、保温时长或功效。
