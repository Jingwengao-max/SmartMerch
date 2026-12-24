# SmartMerch · 智绘商品

**从一张商品照片生成可逐层编辑的电商海报。** 选择固定风格快速排版，或导入参考海报，把它编译成可重复使用的模板。换商品时可以保留版式，出图后仍能单独修改标题、移动商品和调整装饰。

[作品展示](#作品展示) · [系统架构](#系统架构) · [核心技术](#核心技术) · [快速开始](#快速开始) · [本地开发](#本地开发) · [部署](docs/deployment.md) · [运维](docs/operations.md)

## 作品展示

<p align="center">
  <img src="src/assets/images/works/showcase-2-magazine.png" width="32%" alt="柚子叶商品海报，杂志排版">
  <img src="src/assets/images/works/showcase-3-retro.png" width="32%" alt="陶瓷杯商品海报，复古插画">
  <img src="src/assets/images/works/showcase-7-texture.png" width="32%" alt="香水商品海报，拼贴质感">
</p>

<p align="center">
  <img src="src/assets/images/works/showcase-8.jpg" width="32%" alt="青瓷杯商品海报，水墨笔触">
  <img src="src/assets/images/works/showcase-9.jpg" width="32%" alt="高跟鞋商品海报，红黑对比">
  <img src="src/assets/images/works/showcase-10.jpg" width="32%" alt="草莓蛋糕商品海报，花纹底衬">
</p>

选自 [SmartMerch 作品集](src/data/works.ts)。第一排为柚子叶、陶瓷杯和香水，第二排为青瓷杯、高跟鞋和草莓蛋糕。

| 你想做什么 | 在工作室中如何完成 |
| --- | --- |
| 从商品照片开始 | 上传图片，修整抠图，选择固定风格，填写文案并生成候选海报。「简约」风格配合手工文案即可在本地体验 |
| 给系列商品统一版式 | 配置视觉模型，导入参考海报，校正图层和字段后保存模板。下次换图、换文案即可复用 |
| 修改成品 | 在画布中调整文字、位置、旋转、透明度或图片裁剪。导出 PNG 用于发布，登录保存作品可保留图层 |

## 系统架构

SmartMerch 用一个分层文档 `PosterDocument` 连接生成、编辑和导出。固定风格与动态模板使用不同的排版逻辑，输出都包含画布 `canvas` 和元素列表 `elements`。因此，编辑器可以用同一套操作修改两类海报。

![Vue 工作室通过 FastAPI 调用图像处理与排版服务。外部模型按需调用，数据库和图片文件分别持久化。](docs/assets/architecture.svg)

| 模块 | 技术与职责 | 代码入口 |
| --- | --- | --- |
| 工作室 | Vue 3、TypeScript、Vite、Tailwind CSS。管理上传、候选选择、画布编辑和草稿 | [工作室状态](src/composables/useStudio.ts) · [请求与数据类型](src/services/posterApi.ts) |
| API | FastAPI 接收图片和表单，处理资源会话、模板请求和异步任务 | [应用入口](backend/api.py) · [资源访问](backend/services/asset_access.py) |
| 图像处理 | rembg 分割商品，Pillow 测量文字、合成图层并输出图片 | [商品抠图](backend/main.py) · [图层渲染](backend/services/rendering.py) |
| 版式与内容 | Python 编译模板、计算像素位置，按需调用视觉、文本和图像模型 | [模板编译](backend/template_compiler.py) · [实例化](backend/template_instantiate.py) |
| 持久化 | SQLite 保存账号、会话与作品记录，文件系统保存图片、模板和任务快照 | [数据库](backend/db.py) · [作品管理](backend/works.py) |

## 核心技术

### 1. 商品抠图如何保留手工修整

[抠图流程](backend/main.py)先判断输入图片的透明区域是否足以分离主体。需要去背时，先检测边缘背景并尝试去除纯色。如果去除面积太小，或剩余主体接近透明，程序会改用 rembg 分割，减少浅色商品被一同抹掉的情况。

模型分割默认将输入最长边限制为 1024 像素，处理后恢复原始尺寸。进程会复用已加载的模型会话，并用锁串行执行商品分割推理。默认模型为 `isnet-general-use`，加载失败时可回退到 `u2net`。

[上传接口](backend/routers/cutout.py)保留与原图对齐的编辑图，方便笔刷沿原图坐标补回或擦除像素。排版使用裁去透明边距的商品图。[生成前](backend/services/product_image.py)会检查上传任务和文件内容，命中手工修整结果便直接复用，避免再次分割覆盖修改。[查看透明底样例](docs/latest-product-cutout-preview.png)

### 2. 参考海报如何变成可复用模板

同一系列的商品通常共用标题区和商品区。SmartMerch 将版式保存为模板，下次换商品时可以跳过参考图解析，直接替换图片和文案。

1. **解析与校正**。[视觉解析器](backend/poster_analyzer.py)识别参考图中的文字、商品和装饰。用户在[校正页面](src/pages/TemplateImportPage.vue)核对每个图层的边界、用途和遮挡顺序。
2. **编译与保存**。[编译器](backend/template_compiler.py)将校正后的图层整理成模板，用相对坐标记录位置，用字段绑定标明哪些内容可以替换。保存后的版式写入 `template.json`。
3. **实例化与排版**。[实例化模块](backend/template_instantiate.py)将新商品和文案填入对应图层，按画布尺寸换算坐标，再根据商品比例和文字长度调整布局，生成可编辑的 `PosterDocument`。

以仓库内置的[「对比感」模板](backend/builtin_templates/reference-1796698122623/template.json)为例，下面是商品图层的部分字段。

```json
{
  "id": "product",
  "type": "image",
  "role": "product",
  "bindTo": "product",
  "bbox": [0.39, 0.25, 0.61, 0.49],
  "zIndex": 8
}
```

- `bindTo` 指定内容来源。这里放入新商品图，标题层则从 `title` 字段读取文案。
- `bbox` 依次表示左上角的横坐标、纵坐标、宽度和高度相对于画布的比例。对 1280 × 1811 的画布，`_pixel_bbox` 换算得到左上角 `(499, 453)`、宽高 `781 × 887`。这是初始区域，`_fit_product` 还会根据商品比例和可见面积调整实际位置。
- `zIndex` 决定叠放顺序。该模板中商品层为 8，卖点文字层为 9 和 10，重叠时卖点显示在商品上方。

### 3. 固定风格与外部模型如何分工

[固定风格生成器](backend/routers/generation.py)提取商品平均色。杂志、简约、漫画等风格按版式参数生成背景与图层，漫画使用独立配色逻辑。文艺和质感分别交给[刊物排版](backend/literary_zine.py)和[拼贴排版](backend/collage_poster.py)模块处理。候选海报附带预览地址和可编辑文档。

外部模型只参与需要它们的步骤，可按功能分别配置。

| 环节 | 输入与输出 | 接入位置 |
| --- | --- | --- |
| 视觉理解 | 从参考海报提取图层、文字与位置，交给用户校正 | [参考图解析](backend/poster_analyzer.py) |
| 文案与装饰规划 | 按模板字段生成文案，结合商品和装饰槽位组织生图提示词 | [模板文案](backend/template_copywriter.py) · [装饰提示词](backend/decoration_prompt.py) |
| 装饰生图 | 生成独立素材，再放入对应图层。生成或验收失败时保留空槽位 | [图片接口](backend/decoration_generator.py) · [装饰服务](backend/decoration_service.py) |

外部服务可能收到图片和文案，接入前请确认素材使用权限。接口格式及相关变量见[模型配置](docs/deployment.md#模型配置)。

### 4. 从屏幕拖动到 PNG 导出

[图层编辑器](src/components/studio/LayerEditor.vue)以画布像素保存元素位置。假设画布缩放为 50%，向右拖动 30 个屏幕像素，编辑器会把位移除以 `0.5`，得到 60 个画布像素，再处理对齐与边界。缩放预览不会改变输出画布的分辨率。

导出时，编辑器将当前文档提交给 `POST /api/render`。[Pillow 渲染器](backend/services/rendering.py)检查画布尺寸、图层数和像素预算，按 `zIndex` 排序，再处理图片裁剪、[横排或竖排文字测量](backend/text_layout.py)、旋转与透明合成。

**保存作品**还会保留可编辑文档和引用的素材。[作品服务](backend/works.py)先在临时目录准备新版本资源，再更新数据库中的版本引用。并发写入发生版本冲突时，接口返回 HTTP 409，提示刷新后重试。

### 5. 异步生成如何处理排队和断线

工作室通过 `POST /api/templates/{template_id}/generate-async` 提交商品图和文案。[后端](backend/api.py)创建任务，写入初始状态，启动后台线程，随后返回任务编号 `jobId` 和查询地址 `statusUrl`。前端无需保持上传请求一直打开。

后台线程生成海报时，[工作室](src/composables/useStudio.ts)定期请求 `GET /api/generation-jobs/{job_id}`。任务从排队（`queued`）进入执行（`running`），完成后返回结果（`completed`），失败时提供错误信息（`failed`）。[任务模块](backend/generation_jobs.py)优先读取进程内的状态，查不到时再读取磁盘上的任务快照。

| 情况 | 服务如何处理 | 用户如何继续 |
| --- | --- | --- |
| 队列已满 | [并发控制模块](backend/services/job_concurrency.py)默认允许每个进程同时生成 2 个任务，另有 8 个等待名额。满载时返回 HTTP 503 和 `Retry-After: 10` | 等待 10 秒后再提交 |
| 浏览器断线 | 后台任务可继续执行，工作室保留任务编号并重试查询 | 恢复连接后点击「继续查询」，避免重复提交 |
| 生成进程中断 | 读取磁盘快照时，若排队或执行中的任务超过 90 秒没有心跳更新，服务会将其判为中断 | 确认中断后重新生成。快照可供查询，无法恢复中断的计算 |

## 代码导航

```text
src/
├── pages/                 工作室、模板导入、模板编辑、个人作品
├── components/studio/     画布、图层编辑器和操作面板
├── composables/           工作室状态、草稿、认证和作品操作
└── services/              API 客户端与分层文档类型
backend/
├── routers/               抠图、文案、固定风格生成和系统信息
├── services/              渲染、资源访问、图片复用和并发控制
├── builtin_templates/     随代码发布的自由模板
├── template_compiler.py   从校正结果编译模板
├── template_instantiate.py 将商品与字段填入模板
└── generation_jobs.py     进度事件、心跳和磁盘快照
```

## 快速开始

Windows 下建议使用 Node.js 22 和 Python 3.12。在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/Jingwengao-max/SmartMerch.git
cd SmartMerch
.\start-smartmerch.cmd
```

首次启动会安装依赖、构建前端并打开工作室。询问是否配置 AI 服务时，可按回车跳过。如浏览器未打开，请使用终端中 `SmartMerch preview` 后的地址。下次启动可运行 `.\open-smartmerch.cmd`，更新代码后请重新运行完整启动脚本。

**试做第一张海报**。上传 JPG、PNG 或 WebP 商品图，用笔刷修整抠图边缘。选择「简约」，手动填写文案，生成后挑选一张候选海报。试着把标题改成两行，移动商品，再导出 PNG。整个流程无需外部 AI 密钥，首次抠图可能需要下载模型。

**复用一套版式**。按[模型配置](docs/deployment.md#模型配置)接入视觉模型，登录后在 `/template-import` 上传参考海报。校正文字、图层边界、遮挡顺序和字段绑定，点击「编译并保存模板」。回到 `/studio` 换一件商品，检查新标题是否溢出、商品是否遮挡文字。

> 需要以后继续编辑时，登录并保存到「我的作品」。标签页草稿只记录图片地址，刷新后若要重新用笔刷修图，需要再次上传原图。

| 资源 | 可见性与编辑权限 |
| --- | --- |
| 固定模板与[内置自由模板](backend/builtin_templates/index.json) | 各五套，均为只读，可用于生成海报 |
| 自建模板 | 实例内共享，列表和详情公开可读。登录用户可修改或删除，当前未按创建者隔离 |
| [我的作品](backend/works.py) | 按账号校验归属，登录后可在 `/works` 打开、编辑或删除 |

## 本地开发

需要热更新时，分别启动后端和前端。以下两个 PowerShell 窗口均从仓库根目录开始，已完成首次启动可跳过依赖安装。

```powershell
# 终端一 · 安装依赖并启动 FastAPI
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm ci
cd backend
..\.venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000 --reload
```

```powershell
# 终端二 · 启动 Vite
npm run dev
```

打开[工作室](http://127.0.0.1:5173/studio)（以 Vite 输出端口为准）和[交互式 API 文档](http://127.0.0.1:8000/docs)。默认留空 `VITE_API_BASE_URL`，使用 [Vite 代理](vite.config.ts) 转发 API 和资源请求。

在仓库根目录运行检查与构建。

```powershell
npm run typecheck
node --test tests/studio.test.mjs
npm run build
.\.venv\Scripts\python.exe -m unittest discover -s backend -v
```

修改模板和异步任务时，可重点查看[模板编译测试](backend/test_template_compiler.py)、[实例化测试](backend/test_template_instantiate.py)、[任务状态测试](backend/test_generation_jobs.py)和[工作室交互测试](tests/studio.test.mjs)。

## 项目文档

- [部署指南](docs/deployment.md)涵盖 Docker、Railway、Sealos 和模型配置。
- [运维手册](docs/operations.md)涵盖数据备份、账号迁移、更新回滚和故障排查。
- [后端说明](backend/README.md) · [API 契约](backend/API_CONTRACT.md) · [已知问题](docs/known-issues.md)
- [字体许可](backend/FONT_LICENSES.md) · [装饰素材来源](backend/decorations/README.md)
