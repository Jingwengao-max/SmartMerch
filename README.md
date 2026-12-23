# 智绘商品 SmartMerch

SmartMerch 是一个商品海报工作室。上传商品照片，选定版式和文案，即可生成由商品、背景、文字与装饰组成的可编辑海报。你可以在画布上继续排版、导出高清 PNG，或登录保存作品，之后重新打开编辑。

如果已有参考海报，可以先用视觉模型提取版式，在校正页面调整图层和字段，再保存为动态模板。同一套版式可用于不同商品，每次按新商品替换图片、文案和装饰。

[快速开始](#快速开始) · [本地开发](#本地开发) · [部署](#部署) · [API 契约](backend/API_CONTRACT.md)

## 使用工作室

1. 打开 [商品工作室](http://127.0.0.1:5173/studio)（开发模式地址），上传 JPG、PNG 或 WebP 商品图。自动抠图会保留外缘抗锯齿，并把主体内部的半透明像素统一为不透明；之后可以用笔刷补回缺失部分或擦除残留背景。
2. 选择内置风格或已保存的动态模板，填写文案。配置模型后，也可以生成文案建议并逐项修改。
3. 点击生成，选择候选海报。选中图层即可调整位置、尺寸、旋转、透明度、图片裁剪或文字样式。
4. 导出 PNG，或登录后保存到「我的作品」。

**草稿与恢复**　工作室会在当前标签页保存最近一份草稿。刷新后可恢复文案、当前海报和图层编辑。关闭标签页前，请将需要长期保留的海报保存到「我的作品」。草稿仅记录图片地址，重新生成依赖服务器上的抠图仍然有效。刷新后如需使用笔刷，请重新上传原图。

在上传步骤粘贴图片可更换商品，在图层编辑器粘贴图片会新增图层。

| 页面 | 路径 | 用途 |
| --- | --- | --- |
| 工作室 | `/studio` | 上传、生成、图层编辑与导出 |
| 导入参考海报 | `/template-import` | 解析参考图、校正版式并编译模板 |
| 模板编辑 | `/template-editor/:templateId` | 调整模板图层、样式和字段 |
| 我的作品 | `/works` | 查看、重新编辑或删除个人作品 |

## 快速开始

Windows 上建议使用 Node.js 22 和 Python 3.12。从仓库根目录打开 PowerShell，首次启动运行：

```powershell
.\start-smartmerch.cmd
```

脚本会准备 Python 虚拟环境、安装依赖、构建前端并启动本地服务。按终端输出的预览地址打开应用。完成首次安装后，可以用 `.\open-smartmerch.cmd` 快速启动。

内置风格、手工文案、抠图、编辑和导出可以在本地使用。第一次处理需要模型分割的照片时，`rembg` 可能下载模型。

## AI 与抠图配置

按需参考 [根目录环境变量示例](.env.example)，把实际配置写入本地 `.env`。部署时通过平台环境变量注入密钥。

| 配置 | 用途 |
| --- | --- |
| `AI_API_URL`、`AI_API_KEY`、`AI_MODEL` | 参考海报视觉解析及 AI 文案等功能 |
| `AI_TEXT_MODEL` | 为支持的流程指定独立文本模型 |
| `AI_IMAGE_API_URL`、`AI_IMAGE_API_KEY`、`AI_IMAGE_MODEL` | 动态模板的装饰素材生成 |
| `AI_IMAGE_API_FORMAT` | 选择 OpenAI 兼容或 DashScope 图片接口格式 |
| `PRODUCT_CUTOUT_MODEL` | 商品分割默认使用 `isnet-general-use`，也可指定 `u2net` |
| `PRODUCT_CUTOUT_PRELOAD` | Docker 默认设为 1，启动时在后台加载商品模型。设为 0 可改为首次使用时加载 |
| `OMP_NUM_THREADS` | Docker 默认使用 2 个推理线程，适配双核实例 |
| `PRODUCT_CUTOUT_MAX_EDGE` | 设置大图分割的输入最长边，默认 1024 像素，设为 0 可关闭缩放 |

装饰生成不可用或失败时，对应槽位保持为空，不使用程序化兜底素材。使用外部模型时，相关图片或文案可能随请求发送给配置的服务。请使用有权处理的素材，并妥善保管密钥。

### 商品抠图与排查

Docker 镜像内置 ISNet 和 U2Net。主模型加载失败时，服务会复用成功加载的备用模型，重启后重新尝试主模型。纯色背景分块处理，保留原始尺寸的编辑图。同一进程的商品模型推理依次执行，以控制峰值内存。

自动抠图最多等待 90 秒。结果读取失败时先自动重试一次下载，仍失败则保留本地原图，可点击「重新抠图」。手动重试会重新上传，浏览器超时不会中止服务器上已经开始的推理。排查时可查看 `/api/cutout` 的 `Server-Timing` 响应头、容器日志中的 `cutout job=`、`stages_ms` 和结果图片的 HTTP 状态。日志中的耗时从进入处理函数算起，不含客户端上传和排队时间。

## 项目架构

前端使用 Vue 3、TypeScript、Vite 和 Tailwind CSS。后端使用 FastAPI，依靠 Pillow 渲染图层，使用 rembg 进行商品分割。账号、会话及作品记录保存在 SQLite，图片资源保存在运行目录。

| 代码位置 | 职责 |
| --- | --- |
| [src/pages](src/pages) 与 [src/components/studio](src/components/studio) | 页面、上传、候选预览和图层编辑 |
| [backend/api.py](backend/api.py) | FastAPI 应用装配、静态资源和动态模板接口 |
| [backend/routers](backend/routers) | 商品抠图、文案、内置风格生成与系统信息 |
| [backend/services](backend/services) | 海报渲染、本地资源解析和抠图结果复用 |
| [backend/poster_analyzer.py](backend/poster_analyzer.py)、[模板编译](backend/template_compiler.py)与[实例化](backend/template_instantiate.py) | 将参考图转换成可复用版式，再用新商品生成分层海报 |
| [backend/auth.py](backend/auth.py)、[backend/works.py](backend/works.py) | 账号认证和个人作品管理 |

上传抠图会保留一份与原图对齐的编辑图和一份裁剪后的商品图。前者供笔刷修整使用，生成海报时复用匹配的自动或手动抠图结果。动态模板保存图层位置、样式、字段绑定和装饰槽位，生成时据此组装海报。

## 本地开发

在仓库根目录准备依赖：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm ci
```

在第一个 PowerShell 窗口从仓库根目录启动后端：

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000 --reload
```

在第二个窗口从仓库根目录启动前端：

```powershell
npm run dev
```

打开 [Vite 开发页面](http://127.0.0.1:5173/) 或 [FastAPI 接口文档](http://127.0.0.1:8000/docs)。开发环境的 API 和生成资源请求由 Vite 转发到本地后端。

从仓库根目录运行检查与构建：

```powershell
npm run typecheck
node --test tests/studio.test.mjs
npm run build
.\.venv\Scripts\python.exe -m unittest discover -s backend -v
```

## 部署

仓库中的 [Dockerfile](Dockerfile) 会构建前端并由 FastAPI 提供页面和 API，[Railway 配置](railway.toml) 使用 `/api/health` 进行健康检查。容器默认将运行数据写入 `/data`。部署时挂载持久卷，并将 `SMARTMERCH_RUNTIME_DIR` 设为挂载目录。

本地运行数据默认位于 `backend/`。其中 `generated/` 存放生成资源和动态模板，`works/` 存放作品资源，`data/app.db` 存放用户、会话和作品记录。迁移实例时应一起保留这些数据。可选的 Supabase 配置用于任务和反馈元数据记录。

### 动态模板生成任务

每个服务进程默认同时生成 2 张海报，可用 `TEMPLATE_GENERATION_MAX_CONCURRENCY` 调整到 1–8。另有 8 个等待名额，排满后接口返回 HTTP 503，建议 10 秒后重试。

多进程部署时，各进程需要共享同一个运行目录。生成进程每 15 秒更新任务文件的修改时间。其他进程查询时，如果排队或运行中的任务超过 90 秒没有更新，会提示任务中断，需要重新生成。每个进程最多缓存 64 条已结束的任务，约 10 分钟后清理，磁盘上的结果仍可读取。

工作室单次查询进度最多等待 30 秒，整个轮询过程最多等待 15 分钟。网络中断时自动重试进度查询，连续重试 5 次仍失败或轮询超时后保留任务编号。网络恢复时会自动查询，也可以点击「继续查询」。停止轮询不会取消服务器上仍在执行的任务。

### 部署时自动迁移本地账号

仓库中的 `backend/bootstrap/account_bundle.smenc` 是使用 AES-256-GCM 加密的账号迁移包，包含一个本地账号、当前保存的作品记录和作品素材。密文可以随公开代码部署，但解密密钥不能提交到 Git。

首次部署到 Railway 时：

1. 确认服务持久卷挂载在 `/data`，并保持 `SMARTMERCH_RUNTIME_DIR=/data`。
2. 在 Railway Variables 中添加 `SMARTMERCH_ACCOUNT_BUNDLE_KEY`，值为单独交付的 64 位十六进制密钥。
3. 正常部署并启动服务。应用会在首次启动时解密迁移包到临时目录，合并账号与作品到 `/data`，校验数据库记录和全部素材，然后写入 `/data/data/.account_bootstrap.json` 导入标记。
4. 查看启动日志中的“账号迁移包状态：imported，作品数：N”，或访问 `/api/health` 查看 `accountBootstrap.imported=true`、`works=N`。

导入会先备份目标数据库，只合并迁移包中的账号和作品，不会删除部署端其他账号的数据，也不会复制本地登录会话。导入成功后使用原邮箱和密码重新登录即可。同一加密包重复启动会直接跳过；删除密钥变量后服务仍可正常运行。密钥只在首次导入时需要，导入完成后可以从 Railway 变量中移除。

如需手动迁移其他账号，仍可使用下面的通用脚本。

需要把本地某个账号及其作品合并到已部署实例时，先生成本地迁移包（迁移包包含密码哈希和私有作品素材，只通过可信渠道传递，不提交到 Git）：

```powershell
.\.venv\Scripts\python.exe backend\scripts\account_migration.py export `
  --runtime backend --email your@email.com `
  --output output\smartmerch-account.zip
```

部署新版本后，在部署容器内执行先演练、再合并、最后核对：

```bash
python backend/scripts/account_migration.py import --runtime /data --bundle /tmp/smartmerch-account.zip --dry-run
python backend/scripts/account_migration.py import --runtime /data --bundle /tmp/smartmerch-account.zip
python backend/scripts/account_migration.py verify --runtime /data --bundle /tmp/smartmerch-account.zip --email your@email.com
```

`import` 会先备份目标数据库，只合并指定账号和作品，保留部署端其他人的数据；不会复制本地登录会话，迁移后使用原邮箱和密码重新登录即可。

## 项目资料

- [后端使用说明](backend/README.md)与 [API 契约](backend/API_CONTRACT.md)。
- [已知问题](docs/known-issues.md)。参考海报解析结果需要人工核对，特别是复杂背景、重叠文字和低对比度区域。
- [字体来源与许可](backend/FONT_LICENSES.md)和[装饰素材来源](backend/decorations/README.md)。

### 模板权限

系统内置模板分为两类：**固定模板**是由代码提供的 5 套固定风格；**自由模板**是固化在 `backend/builtin_templates/` 并随代码部署的 5 套解析版式。两类都是只读、不可编辑、重命名或删除。用户从参考海报新解析生成的自有模板保存在运行数据的 `generated/templates/`，登录后可以保存、编辑、重命名和删除；模板列表和使用生成不要求管理员身份。
