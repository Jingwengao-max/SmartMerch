# 智绘商品 SmartMerch

SmartMerch 是一个面向课程实验和竞赛展示的 AI 商品海报工作流。它支持两种创作方式：

- 商品图直接生成：上传商品照片，自动抠图、生成文案、排版、编辑并导出。
- 参考海报复用：上传参考海报，解析排版元素并保存为动态模板，再用新商品复用模板生成作品。

当前 `cxy-work` 分支的重点是“参考海报解析与模板复用”，不是简单地把原海报当作背景重新贴字。系统最终复用的是结构化布局、文字样式、图层关系、纯色背景和装饰槽位。

## 一、核心能力

### 1. AI 解析参考海报

- 上传参考海报，由视觉模型识别标题、商品、价格、卖点、装饰等元素。
- 返回结构化的位置、尺寸、语义角色、图层顺序、透明度和可编辑文字样式。
- AI 结果只是初稿，可在校正页继续修改，不会直接进入最终模板。

### 2. 模板校正与保存

解析结果进入三栏式校正页：

- 左侧查看并调整图层顺序。
- 中间拖动、缩放和修改 JSON 框，支持新增、删除和八方向缩放。
- 右侧调整语义角色、X/Y/宽/高、透明度、字体、字号、对齐、颜色等属性。

保存后编译为可复用模板。模板不会保留原海报图片，只保留：

- 结构化图层的归一化坐标；
- 可替换文案字段；
- 字体、字号、行高、字距和对齐方式；
- 图层次序、透明度和旋转；
- 参考海报主背景对应的纯色颜色。

### 3. 使用动态模板生成海报

在工作室中选择已保存模板并上传新商品后，系统会：

1. 抠除商品背景；
2. 调用 AI 生成匹配模板字段的文案；
3. 按原 JSON 框替换商品和文字；
4. 生成与模板风格协调的装饰素材；
5. 输出可继续编辑的分层画布和高清预览。

商品优先严格放入参考框。如果商品形状与原框差异较大，导致有效面积小于框面积的 `2/3`，系统会按商品真实比例放大到接近原框面积，但不超出原框或画布。

### 4. 标题排版与字体选择

标题长度限制为最多 9 个字，并固定按以下规则分行：

| 字数 | 行数 |
| --- | --- |
| 1 / 2 / 3 | 1 / 1 / 1 |
| 4 / 6 / 8 | 2 / 2 / 2 |
| 9 | 3 |
| 5 / 7 | 2 |

标题遵循从左到右、从上到下的顺序，并保证下面任意一行不会比上一行更长。文字优先在不超出 JSON 框高度的前提下放大字号；只有两行时使用更宽松的行距。

系统内置 17 套中英文字体，分为极简高级、花哨奢华、中国风、科技风、正式风等组。主标题会自动调用 `title_font_selector.py`：

- 先根据模板风格、商品标题和语气选择候选字体组；
- 再按真实标题框逐字体排版；
- 选择能够保持最大有效字号且完整放入框内的字体。

用户手动修改字体后，自动推荐不会覆盖人工选择。

### 5. AI 装饰生成

模板中的每个装饰槽位都必须有输出，包括：

- 单一几何图形；
- 真实物品素材；
- 原海报对应位置的点缀或强调元素。

当前自动生成链路直接使用图片模型，不依赖本地素材检索。为了避免模型把“装饰”理解成铁艺框、线稿或海报边框，生成阶段会：

- 把目标主体放在提示词最前面；
- 明确区分“真实物品”和“几何图形”；
- 禁止文字、Logo、水印和多个主体；
- 固定使用亮绿背景 `#00FF00`，禁止渐变、阴影和地面；
- 用颜色键控去除背景，其中包括镂空和网眼内部的背景；
- 用视觉模型检查生成结果是否真的是指定主体；
- 语义不匹配时自动用更严格的提示重试一次；
- 两次失败后使用按叶、枝、松果、石、花等语义生成的稳定兜底图形。

每次生成的完整提示、尝试次数、视觉校验结果、失败原因和原始图片路径都会记录到任务目录下的 `decoration_plan.json`。

### 6. 图层编辑与导出

- 点击画布元素可连续选中。
- 支持拖动、八方向缩放、辅助对齐线、图层拖动排序和图层折叠。
- 支持撤销、重做、透明度、字体和文本样式调整。
- 支持编辑和导出高清 PNG。

## 二、页面入口

| 页面 | 地址 | 用途 |
| --- | --- | --- |
| 首页 | `/` | 项目介绍和能力入口 |
| 商品海报工作台 | `/studio` | 上传商品、生成、编辑和导出 |
| 参考海报导入 | `/template-import` | 上传参考海报、校正解析结果并编译模板 |
| 模板编辑 | `/template-editor/:templateId` | 修改已保存模板 |

## 三、技术架构

### 前端

- Vue 3、TypeScript、Vite；
- Tailwind CSS；
- Canvas 分层编辑器和模板校正画布；
- Vue Router 页面路由；
- 17 套中英文字体。

### 后端

- Python、FastAPI、Pillow、NumPy；
- `rembg` 自动抠图和透明背景处理；
- `jieba` 中文分词和标题语义切分；
- OpenAI 兼容的视觉、文本和图片生成接口。

### 主要模块

| 模块 | 作用 |
| --- | --- |
| `backend/poster_analyzer.py` | 视觉模型解析参考海报、规范坐标和文字样式 |
| `backend/template_compiler.py` | 将校正后的解析结果编译为动态模板 |
| `backend/template_instantiate.py` | 使用新商品和新文案实例化模板 |
| `backend/template_store.py` | 模板保存、读取、校验和删除 |
| `backend/template_copywriter.py` | 根据模板字段和商品信息生成动态文案 |
| `backend/decoration_prompt.py` | 将模板槽位转成装饰语义提示 |
| `backend/decoration_generator.py` | 图片生成、绿幕抠图、语义校验和原始素材保留 |
| `backend/decoration_service.py` | 装饰重试、语义兜底和槽位填充 |
| `backend/title_font_selector.py` | 主标题语义字体分组与框内适配 |
| `backend/font_catalog.py` | 字体目录和字体文件解析 |
| `backend/main.py` | 商品上传抠图入口 |
| `backend/api.py` | FastAPI 接口、静态资源和后端渲染 |

## 四、目录结构

```text
SmartMerch/
├── src/
│   ├── components/studio/       上传、编辑、图层面板和预览组件
│   ├── composables/useStudio.ts 商品生成与编辑流程状态
│   ├── pages/StudioPage.vue     商品海报工作台
│   ├── pages/TemplateImportPage.vue
│   ├── pages/TemplateEditorPage.vue
│   ├── services/posterApi.ts    前后端 API 封装
│   └── styles/fonts.css         字体声明
├── backend/
│   ├── api.py                   后端接口与静态页面服务
│   ├── poster_analyzer.py       参考海报解析
│   ├── template_compiler.py     模板编译
│   ├── template_instantiate.py  模板实例化
│   ├── template_store.py        模板持久化
│   ├── template_copywriter.py   动态模板文案
│   ├── decoration_*.py          装饰规划、生成、校验和兜底
│   ├── title_font_selector.py   标题自动字体选择
│   ├── font_catalog.py          字体目录
│   ├── decorations/             带来源与许可证信息的素材库
│   ├── training/                版式实验数据
│   ├── tests                    后端回归测试
│   └── API_CONTRACT.md          前后端字段约定
├── docs/                        字体、素材和规划日志示例
├── start-smartmerch.cmd         Windows 首次启动
├── open-smartmerch.cmd          已安装后的快速启动
├── start.ps1                    安装、构建和启动脚本
└── README.md
```

运行时生成的图片、模板、作品和日志默认写入 `backend/generated/`，该目录不会提交到 Git。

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
6. 启动后端并打开工作室页面。

完成首次安装后，可通过 `open-smartmerch.cmd` 快速启动。

如果 Python 不在默认位置：

```powershell
$env:SMARTMERCH_PYTHON = "D:\Python312\python.exe"
.\start-smartmerch.cmd
```

首次运行如遇普通照片抠图，`rembg` 可能下载分割模型。透明 PNG 不需要下载。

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

如果未配置图片生成，装饰槽位仍会使用程序化语义兜底，不会留空。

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

FastAPI 接口文档：

```text
http://127.0.0.1:8000/docs
```

## 九、主要接口

| 方法 | 地址 | 用途 |
| --- | --- | --- |
| GET | `/api/health` | 后端、AI 和运行状态 |
| GET | `/api/fonts` | 获取字体目录 |
| POST | `/api/cutout` | 商品图抠图 |
| POST | `/api/copy` | 生成文案建议 |
| POST | `/api/copy/refine` | 按意见改写文案 |
| POST | `/api/templates/analyze-reference` | AI 解析参考海报 |
| POST | `/api/templates/compile` | 将校正结果编译成模板 |
| POST | `/api/templates` | 保存模板 |
| GET | `/api/templates` | 获取模板列表 |
| GET | `/api/templates/{id}` | 读取模板详情 |
| PUT | `/api/templates/{id}` | 更新模板 |
| POST | `/api/templates/{id}/generate` | 使用动态模板生成作品 |
| POST | `/api/templates/{id}/copy` | 使用模板字段生成文案 |
| POST | `/api/templates/{id}/copy/refine` | 重写模板文案 |
| POST | `/api/templates/{id}/instantiate` | 实例化已有模板 |
| POST | `/api/render` | 将分层文档导出为 PNG |

字段定义见 [`backend/API_CONTRACT.md`](backend/API_CONTRACT.md)。

## 十、测试与构建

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

- 解析框坐标和文字样式；
- 模板编译、持久化和实例化；
- 商品框内缩放与面积适配；
- 标题分行、字号和字体选择；
- 装饰绿幕抠图、镂空、细线和小物件；
- 生成素材语义校验与重试；
- API 字段和渲染文档兼容性。

如果本地未放入可选的 `vendor/poster-design`，对应测试会自动跳过。

## 十一、数据和隐私

- `backend/generated/` 保存运行时的原图、抠图、模板、素材和预览，不进入 Git。
- 参考海报原图不会继续作为模板背景使用，模板只保留纯色背景和结构数据。
- 原始商品图、参考海报和生成结果会发送给所配置的 AI 服务，请使用有权处理的数据。
- AI 生成的文案、边框和装饰必须人工核对，不要虚构品牌、规格、材质、价格或功效。
- 图片生成失败时保留的 `raw_*.png` 只用于排查抠图和语义问题。

## 十二、字体与素材许可

- 字体清单和来源见 [`backend/FONT_LICENSES.md`](backend/FONT_LICENSES.md)。
- 真实装饰素材的来源、许可证和原始链接见 [`backend/decorations/README.md`](backend/decorations/README.md)。
- 字体“可免费商用”不等于可以随应用重新分发，正式部署前需要核对每款字体的嵌入和再分发许可。
- 可选的 `poster-design` 源码遵循其自身许可证；当前项目默认不提交该第三方源码。

## 十三、当前限制

- AI 对参考海报的首次解析仍需人工校正，尤其是重叠文字、低对比度和复杂装饰。
- 当前文字检测和商品检测仍以视觉模型为主，尚未接入独立 OCR 检测链路。
- 大多数内置中文字体覆盖常用简体字，生僻字可能需要字体回退。
- 装饰图片生成依赖外部模型；图片模型不稳定时会使用程序化语义兜底。
- 纯手绘、严重遮挡或极低分辨率的参考海报可能需要重新上传更清晰的版本。

## 十四、后续方向

- 接入 OCR 和专用目标检测，提高参考海报文字与商品框精度；
- 建立可检索、可审核的装饰素材库；
- 增加模板版本、标签和推荐；
- 扩展行业版式和海报质量评价指标；
- 支持账号、项目历史和云端作品管理；
- 根据用户修改记录优化模板检索和字体推荐。
