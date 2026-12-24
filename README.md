# SmartMerch · 智绘商品

**把商品照片做成可逐层编辑的海报。** 选一种风格快速出图，或从参考海报提取版式，换一件商品继续用。生成后仍能单独修改标题、移动商品、裁剪图片，最后导出 PNG。

[快速开始](#快速开始) · [技术亮点](#技术亮点) · [系统架构](#系统架构) · [本地开发](#本地开发) · [部署指南](docs/deployment.md) · [运维手册](docs/operations.md)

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

以上六张海报来自 [SmartMerch 作品集](src/data/works.ts)。第一排依次为柚子叶、陶瓷杯和香水，第二排为青瓷杯、高跟鞋和草莓蛋糕。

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

## 技术亮点

### 同一套版式，替换不同商品

[解析器](backend/poster_analyzer.py)从参考图提取版式，用户校正后，[编译器](backend/template_compiler.py)将图层位置、文字样式、字段绑定和装饰槽位写入模板。[实例化模块](backend/template_instantiate.py)再把新商品和文案填进对应位置。比如系列商品可以共用标题区和商品区，每次只替换商品图、品名与卖点。

### 抠图与排版共用一次修整结果

[抠图服务](backend/routers/cutout.py)保留两份图像。与原图对齐的版本供笔刷修整，裁去透明边距的版本用于海报排版。[生成阶段](backend/services/product_image.py)复用匹配的自动或手动抠图，避免重新分割覆盖手工修正。[查看透明底抠图样例](docs/latest-product-cutout-preview.png)

### 从候选预览到可编辑作品

[固定风格生成器](backend/routers/generation.py)为候选海报返回预览图和分层文档。[图层编辑器](src/components/studio/LayerEditor.vue)可调整位置、尺寸、旋转、透明度、裁剪和文字样式。导出时将当前文档交给 Pillow 渲染，保存作品时则保留可继续编辑的文档和素材。

### 长任务可继续查询

动态模板生成会返回任务编号。[后端](backend/generation_jobs.py)记录进度和心跳，[工作室](src/composables/useStudio.ts)在网络中断后重试查询。若页面提示「继续查询」，可以沿用原任务编号，避免重复提交生成请求。

## 系统架构

![SmartMerch 系统架构。Vue 工作室通过 FastAPI 调用商品抠图、版式生成和图层渲染，按需接入外部模型，使用 SQLite 与文件系统保存数据。](docs/assets/architecture.svg)

前端通过 [posterApi.ts](src/services/posterApi.ts) 访问 [FastAPI](backend/api.py)。开发时由 Vite 代理请求，部署后由 FastAPI 同时提供前端页面和 API。固定风格可以本地运行，参考图解析、AI 文案和装饰生图按需接入外部服务。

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

## 项目文档

- [部署指南](docs/deployment.md)涵盖 Docker、Railway、Sealos 和模型配置。
- [运维手册](docs/operations.md)涵盖数据备份、账号迁移、更新回滚和故障排查。
- [后端说明](backend/README.md) · [API 契约](backend/API_CONTRACT.md) · [已知问题](docs/known-issues.md)
- [字体许可](backend/FONT_LICENSES.md) · [装饰素材来源](backend/decorations/README.md)
