# 智绘商品 SmartMerch

SmartMerch 是一个面向课程实验和竞赛展示的 AI 商品海报工作流。它既可以直接根据商品图生成海报，也可以先解析参考海报、人工校正排版，再保存成动态模板供后续商品复用。

项目把图像抠图、多模态理解、文案生成、模板编译、装饰生成、分层编辑、账号认证、作品保存和高清导出组合成一条完整链路，不是简单地把商品图贴在原海报上。

## 一、核心能力

### 1. 商品图直接生成

- 上传 JPG、PNG 或 WEBP 商品照片。
- 使用 `rembg` 自动抠图；已经处理好的透明 PNG 会直接使用。
- 根据模板或学习版式生成 1080×1440 商品海报。
- 支持英文标题、卖点、品牌口号、标签和徽章文字。
- AI 文案结果可人工修改，也可以按意见局部重写。

### 2. 文艺风格

“文艺”风格是一条独立的 3:5 极简刊物分层生成路线，不需要配置生图 API。SmartMerch 在本地根据文案稳定生成带有扫描明暗、细颗粒、纸张纤维和少量尘点的暖色纸张背景，再将商品、强调色块、标注线和准确文字组装为 9 个独立图层。商品图片和文案均不会发送给外部图片生成服务。

“质感”风格采用本地不完美印刷拼贴路线：暖白纸、大面积专色色场、单一撕纸揭示、原色商品、下方信息卡和一处黄色跳色组成 11 个可编辑图层。专色根据商品颜色自动选择；商品直接复用原始透明抠图，不进行灰度或半调处理，纸片素材在本地生成且不调用生图 API。

### 3. AI 解析参考海报

- 上传参考海报，由视觉模型识别标题、商品、价格、卖点、装饰等元素。
- 返回结构化的位置、尺寸、语义角色、图层顺序、透明度和文字样式。
- AI 结果只作为初稿，必须在校正页面确认后才能编译成模板。

### 4. 模板校正与保存

解析结果进入三栏式校正页：

- 左侧调整图层顺序。
- 中间拖动、旋转和修改 JSON 框，支持新增、删除和八方向伸缩；倾斜框会随模板进入最终渲染。
- 右侧调整语义角色、X/Y/宽/高、透明度、字体、字号、对齐和颜色。

模板不会保留原海报图片，只保存：

- 图层的归一化坐标；
- 可替换文案字段和绑定关系；
- 字体、字号、行高、字距和对齐方式；
- 图层次序、透明度、旋转和镜像；
- 参考海报主背景对应的纯色颜色；
- 装饰槽位的功能、类型和位置。

### 5. 动态模板复用

在工作室中选择已保存模板并上传新商品后，系统会：

1. 抠除商品背景；
2. 根据模板字段生成动态文案；
3. 按原 JSON 框替换商品和文字；
4. 为每个装饰槽位生成新素材；
5. 输出可继续编辑的分层画布和高清海报。

商品优先严格放入参考框。若商品与原框宽高比差异过大，使有效面积小于原框的 `2/3`，系统会保持比例放大到接近原框面积但不超过，并让底边与原框底边对齐。

### 6. 标题排版与字体选择

标题最多 9 个字，并固定分行：

| 字数 | 行数 |
| --- | --- |
| 1 / 2 / 3 | 1 |
| 4 / 6 / 8 | 2 |
| 5 / 7 | 2 |
| 9 | 3 |

标题保持从左到右、从上到下的顺序，并保证下面任意一行不会比上一行更长。优先在不超出 JSON 框高度的前提下放大字号；两行标题使用更宽松的行距。

系统内置 17 套中英文字体，覆盖极简高级、花哨奢华、中国风、科技风、正式风和手写风格。主标题会自动：

- 根据模板风格、商品标题和语气提取字体风格特征；
- 按字体风格匹配度选择候选，不让字号成为主要排序依据；
- 用候选字体逐一在真实标题框中排版，把完整放入框内作为硬条件；
- 除标题外，同一张海报的所有文字统一使用一套可读性正文字体。

用户手动修改字体后，自动推荐不会覆盖人工选择。

### 7. AI 装饰生成

每个装饰槽位都必须交付，不允许空输出。系统会根据模板功能、位置、主次、当前商品和槽位尺寸直接生成装饰素材。

为避免模型把“装饰”理解成铁艺框或随机线稿，生成链路会：

- 把目标主体放在提示词最前面；
- 区分“真实物品”和“几何图形”；
- 禁止文字、Logo、水印和多个主体；
- 要求模型使用与主体明显区分、无纹理的单一纯色背景；
- 禁止渐变、地面、投影和倒影；
- 通过 BiRefNet Lite 分割纯色背景，并自适应决定是否启用 alpha matting；
- 用视觉模型检查素材是否符合指定主体；
- 语义不匹配时换更严格的提示重试一次；
- 两次失败后按叶、枝、松果、石、花等关键词使用稳定兜底图形。

完整提示、尝试记录、视觉校验、失败原因和原始图片路径都会写入任务目录下的 `decoration_plan.json`。

### 8. 图层编辑与导出

- 点击画布对象即可持续选中。
- 支持拖动、八方向伸缩、旋转手柄、辅助对齐线、图层拖动排序和图层折叠。
- 支持撤销、重做、透明度、字体和文字样式调整。
- 每次文字修改或框体伸缩后都会测量实际字体边界，自动缩字保证内容不超出自己的 JSON 框。
- 支持服务端渲染和高清 PNG 导出。

### 9. 账号与作品库

- 使用邮箱和密码注册、登录、退出。
- 密码使用 `scrypt` 哈希，服务端 Session 通过 HttpOnly Cookie 维持。
- 登录后可把当前作品保存到个人作品库。
- 作品可以重新打开、继续编辑和删除。
- 未登录仍可使用生成、编辑和导出；保存作品时会提示登录。

## 二、页面入口

| 页面 | 地址 | 用途 |
| --- | --- | --- |
| 首页 | `/` | 项目介绍和能力入口 |
| 商品海报工作台 | `/studio` | 上传商品、生成、编辑、保存和导出 |
| 参考海报导入 | `/template-import` | 上传参考海报、校正解析结果并编译模板 |
| 模板编辑 | `/template-editor/:templateId` | 修改已保存模板 |
| 我的作品 | `/works` | 查看、打开和删除登录用户的作品 |

## 三、技术架构

### 前端

- Vue 3、TypeScript、Vite、Tailwind CSS；
- Vue Router；
- Canvas 分层编辑器和模板校正画布；
- 邮箱登录弹窗、作品库和个人作品页面；
- 17 套中英文字体。

### 后端

- Python、FastAPI、Pillow、NumPy；
- `rembg` 自动抠图和透明背景处理；
- `jieba` 中文分词和标题语义切分；
- OpenAI 兼容的视觉、文本和图片生成接口；
- SQLite 保存用户、Session、作品和资源；
- 服务端账号认证和作品权限隔离。

### 主要模块

| 模块 | 作用 |
| --- | --- |
| `backend/api.py` | FastAPI 接口、静态资源和海报渲染 |
| `backend/main.py` | 商品抠图和基础生成入口 |
| `backend/poster_analyzer.py` | 视觉模型解析参考海报 |
| `backend/template_compiler.py` | 将校正结果编译为动态模板 |
| `backend/template_instantiate.py` | 使用新商品和文案实例化模板 |
| `backend/template_store.py` | 模板保存、读取、校验和删除 |
| `backend/template_copywriter.py` | 模板字段动态文案 |
| `backend/decoration_prompt.py` | 装饰语义规划 |
| `backend/decoration_generator.py` | 图片生成、BiRefNet 分割、边缘平滑和语义校验 |
| `backend/decoration_service.py` | 装饰重试、语义兜底和槽位填充 |
| `backend/title_font_selector.py` | 标题字体分组和框内适配 |
| `backend/font_catalog.py` | 字体目录与文件解析 |
| `backend/auth.py` / `db.py` | 注册、登录、Session 和 SQLite |
| `backend/works.py` | 作品保存、查询、更新、删除与资源持久化 |

## 四、目录结构

```text
SmartMerch/
├── src/
│   ├── components/auth/         登录和注册弹窗
│   ├── components/studio/       上传、生成、图层面板和预览
│   ├── components/works/        作品库卡片
│   ├── composables/useStudio.ts 生成与编辑流程状态
│   ├── composables/useAuth.ts   登录状态与续存
│   ├── composables/useWorks.ts  作品保存与作品库
│   ├── pages/StudioPage.vue     商品海报工作台
│   ├── pages/TemplateImportPage.vue
│   ├── pages/TemplateEditorPage.vue
│   ├── pages/WorksPage.vue
│   └── services/                posterApi / authApi / worksApi
├── backend/
│   ├── api.py
│   ├── auth.py / db.py
│   ├── works.py
│   ├── poster_analyzer.py
│   ├── template_compiler.py
│   ├── template_instantiate.py
│   ├── template_store.py
│   ├── template_copywriter.py
│   ├── decoration_*.py
│   ├── title_font_selector.py
│   ├── font_catalog.py
│   ├── decorations/             带来源和许可证的素材库
│   ├── training/                版式实验数据
│   ├── API_CONTRACT.md
│   └── requirements.txt
├── docs/                        字体、素材和规划日志示例
├── start-smartmerch.cmd
├── open-smartmerch.cmd
├── start.ps1
├── Dockerfile
└── railway.toml
```

运行时生成的图片、模板、作品和日志默认写入 `backend/generated/` 或指定的运行目录，不提交到 Git。

## 五、运行环境

- Windows 10/11；
- Git；
- Node.js 20 或更高版本；
- Python 3.11–3.14。

## 六、一键启动

首次运行：

```powershell
.\start-smartmerch.cmd
```

也可以双击：

```text
启动海报工作室.bat
```

脚本会自动：

1. 检查 Node.js 和 Python；
2. 创建独立的 `.venv`；
3. 安装前后端依赖；
4. 构建前端；
5. 询问是否配置 AI；
6. 启动后端并打开页面。

完成首次安装后，可通过 `open-smartmerch.cmd` 快速启动。

如果 Python 不在默认位置：

```powershell
$env:SMARTMERCH_PYTHON = "D:\Python312\python.exe"
.\start-smartmerch.cmd
```

首次处理普通照片时，`rembg` 可能需要下载分割模型；透明 PNG 不需要。

## 七、配置 AI

真实密钥只能保存在本地 `.env` 或部署平台环境变量中。`.env` 已被 Git 忽略。

最小视觉配置：

```text
AI_API_URL=https://example.com/v1
AI_API_KEY=replace-with-your-key
AI_MODEL=qwen3-vl-plus
```

可用变量：

| 变量 | 用途 |
| --- | --- |
| `AI_API_URL` / `AI_API_KEY` / `AI_MODEL` | 视觉解析、文案生成和素材语义校验 |
| `AI_TEXT_MODEL` | 可选的纯文本规划模型 |
| `AI_IMAGE_API_URL` / `AI_IMAGE_API_KEY` / `AI_IMAGE_MODEL` | 装饰图片生成 |
| `AI_IMAGE_API_FORMAT` | `openai` 或 `dashscope` |
| `AI_IMAGE_MIN_EDGE` / `AI_IMAGE_MAX_EDGE` | 生成图片尺寸范围 |

未配置图片生成时，装饰槽位仍会使用程序化语义兜底，不会留空。

## 八、开发模式

后端：

```powershell
cd backend
py -m pip install -r requirements.txt
py -m uvicorn api:app --host 127.0.0.1 --port 8000 --reload
```

前端：

```powershell
npm install
npm run dev
```

默认访问：

```text
http://127.0.0.1:5173/
```

Vite 会把 `/api`、`/generated`、`/works-static`、`/decorations` 和 `/poster-design-static` 转发到 `http://127.0.0.1:8000`。如需连接其他后端，可创建 `.env.local`：

```text
VITE_API_BASE_URL=http://你的后端地址:端口
```

FastAPI 接口文档：

```text
http://127.0.0.1:8000/docs
```

## 九、主要接口

| 方法 | 地址 | 用途 |
| --- | --- | --- |
| GET | `/api/health` | 后端、AI、版式和数据库状态 |
| GET | `/api/fonts` | 获取字体目录 |
| POST | `/api/cutout` | 商品图抠图 |
| POST | `/api/copy` | 生成商品文案建议 |
| POST | `/api/copy/refine` | 按意见改写文案 |
| POST | `/api/templates/analyze-reference` | AI 解析参考海报 |
| POST | `/api/templates/compile` | 将校正结果编译成模板 |
| POST | `/api/templates` | 保存模板 |
| GET | `/api/templates` | 获取模板列表 |
| GET | `/api/templates/{id}` | 读取模板详情 |
| PUT | `/api/templates/{id}` | 更新模板 |
| POST | `/api/templates/{id}/generate` | 使用动态模板生成作品 |
| POST | `/api/templates/{id}/copy` | 生成模板字段文案 |
| POST | `/api/templates/{id}/copy/refine` | 重写模板文案 |
| POST | `/api/templates/{id}/instantiate` | 实例化已有模板 |
| POST | `/api/render` | 将分层文档导出为 PNG |
| POST | `/api/feedback` | 保存用户选择反馈 |
| POST | `/api/auth/register` | 注册账号 |
| POST | `/api/auth/login` | 登录 |
| GET | `/api/auth/me` | 获取当前登录用户 |
| POST | `/api/auth/logout` | 退出登录 |
| POST | `/api/works` | 保存作品 |
| GET | `/api/works` | 获取当前用户作品列表 |
| GET | `/api/works/{id}` | 获取作品详情 |
| PUT | `/api/works/{id}` | 更新作品 |
| DELETE | `/api/works/{id}` | 删除作品 |

字段定义见 [`backend/API_CONTRACT.md`](backend/API_CONTRACT.md)。

## 十、数据库与部署

本地默认使用 SQLite。设置 `SMARTMERCH_RUNTIME_DIR` 后，数据库、生成文件、模板和作品会写入该运行目录。

Railway 部署：

1. 使用仓库中的 `Dockerfile` 和 `railway.toml` 创建服务；
2. 添加持久卷并挂载到 `/data`；
3. 配置 AI 环境变量；
4. 设置 `SMARTMERCH_RUNTIME_DIR=/data`；
5. 访问 `/api/health` 检查服务状态。

可选 Supabase 元数据持久化：

```text
SUPABASE_URL=https://你的项目.supabase.co
SUPABASE_SECRET_KEY=仅服务端使用的密钥
```

真实密钥不得提交到 GitHub。未配置 Supabase 时，本地 SQLite、海报生成和作品功能仍可运行。

## 十一、海报版式实验

仓库保留 4 张烘焙商品海报的小样本版式实验数据。训练数据位于 `backend/training/`，训练结果位于 `backend/models/`。

重新训练版式：

```powershell
cd backend
py train_layout_model.py
```

该模块使用归一化区域坐标、颜色角色和商品特征构建可解释版式先验。动态模板功能独立于该训练数据，可将用户上传的参考海报编译成新模板。

## 十二、测试与构建

```powershell
# 前端类型检查
npm run typecheck

# 前端正式构建
npm run build

# 标题快速测试
npm run test:title

# 模板、装饰和字体测试
npm run test:templates

# 完整后端测试
py -m unittest discover -s backend -p "test*.py" -v
```

测试覆盖：

- 账号注册、登录、Session 和作品权限；
- 解析框坐标和文字样式；
- 模板编译、持久化和实例化；
- 商品框内缩放与面积适配；
- 标题分行、字号和字体选择；
- 装饰纯色背景分割、镂空、细线、小物件和 alpha 边缘平滑；
- 素材文字检测、主体语义校验和重试；
- API 字段、作品资源和渲染文档兼容性。

如果本地未放入可选的 `vendor/poster-design`，对应测试会自动跳过。

## 十三、数据和隐私

- `backend/generated/`、SQLite 数据库、作品资源、日志和模型缓存不应提交到 Git。
- 参考海报原图不会继续作为模板背景使用，模板只保留纯色背景和结构数据。
- 原始商品图、参考海报和生成结果会发送给所配置的 AI 服务，请使用有权处理的数据。
- AI 生成的文案、边框和装饰必须人工核对，不要虚构品牌、规格、材质、价格或功效。
- 图片生成失败时保留的 `raw_*.png` 只用于排查抠图和语义问题。
- 服务端密钥不得暴露给浏览器或写入公开示例文件。

## 十四、字体与素材许可

- 字体清单和来源见 [`backend/FONT_LICENSES.md`](backend/FONT_LICENSES.md)。
- 真实装饰素材的来源、许可证和原始链接见 [`backend/decorations/README.md`](backend/decorations/README.md)。
- 字体“可免费商用”不等于可以随应用重新分发，正式部署前需要核对每款字体的嵌入和再分发许可。
- 可选的 `poster-design` 源码遵循其自身许可证；当前项目默认不提交该第三方源码。

## 十五、常见问题

### 尚未配置视觉 AI

当前后端进程没有读到 `AI_API_URL` 或 `AI_API_KEY`。没有视觉模型时仍可手工填写文案并使用编辑和导出功能。

### 动态模板解析不准确

AI 解析是初稿。请在校正页确认 JSON 框、文字角色和图层顺序后再编译；重叠文字和低对比度海报尤其需要人工修正。

### 装饰生成失败

查看任务目录下的 `decoration_plan.json`，其中包含每次尝试的提示、校验结果、错误和 `raw_*.png` 路径。没有图片模型时会使用程序化语义兜底。

### 页面端口或 API 连接失败

使用终端最新输出的 `SmartMerch preview:` 地址。开发模式默认前端为 `5173`、后端为 `8000`，并依赖 Vite 代理转发 API 和静态资源。

## 十六、当前限制

- AI 对参考海报的首次解析仍需人工校正，尤其复杂背景和遮挡文字。
- 当前文字和商品检测以视觉模型为主，尚未接入独立 OCR 检测链路。
- 大多数内置中文字体覆盖常用简体字，生僻字可能需要字体回退。
- 装饰图片生成依赖外部模型；模型不稳定时会使用程序化语义兜底。
- 账号和作品默认存储在本地 SQLite；多实例部署需要共享数据库或持久卷方案。

## 十七、后续方向

- 接入 OCR 和专用目标检测，提高文字与商品框精度；
- 建立可检索、可审核的装饰素材库；
- 增加模板版本、标签和推荐；
- 扩展行业版式和海报质量评价指标；
- 根据用户修改记录优化模板检索和字体推荐；
- 完善多实例部署和云端作品同步。
