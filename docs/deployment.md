# SmartMerch 部署指南

[项目首页](../README.md) · [运维手册](operations.md)

容器内由 FastAPI 提供构建后的页面和 API。首次部署建议先运行一个实例，挂载持久卷，完成一次不依赖外部 AI 的生成和保存，再接入模型。

## Docker

从干净的源码目录构建镜像。当前 [Dockerfile](../Dockerfile) 会复制整个后端目录，而 [.dockerignore](../.dockerignore) 未排除 `backend/works/`。构建前确认上下文中没有本地作品、`backend/.env`、迁移包明文或私有配置。构建过程需要联网下载依赖以及 ISNet、U2Net 模型。

```bash
docker build -t smartmerch .
docker run -d --name smartmerch -e PORT=8000 -p 127.0.0.1:8000:8000 -v smartmerch-data:/data smartmerch
```

打开 [工作室](http://127.0.0.1:8000/studio) 和 [健康检查](http://127.0.0.1:8000/api/health)。容器内由 FastAPI 同时提供页面和 API。**请显式传入 `PORT=8000`**，否则 `api.py` 会进入本地预览模式，绑定容器内的回环地址和自动选择的端口。

以上命令仅向宿主机本地开放端口。需要传入模型配置时，将仅含后端变量的配置文件放在构建目录外，并在创建容器时通过 `--env-file` 传入。已经创建的容器需要用新环境重新创建，保留原来的数据卷。

## Railway

[railway.toml](../railway.toml) 指定使用 Dockerfile 构建，默认一个副本，健康检查路径为 `/api/health`，超时为 300 秒。保留平台注入的 `PORT`，挂载持久卷至 `/data`，将 `SMARTMERCH_RUNTIME_DIR` 设为 `/data`。使用 HTTPS 时按下方配置 Cookie 和来源。

## Sealos Cloud

在应用管理中新建应用。以下为起步配置，可根据峰值内存和生成耗时调整。

| 配置项 | 建议值 |
| --- | --- |
| 镜像 | `ghcr.io/jingwengao-max/smartmerch:latest`，生产环境可固定为[构建记录](../.github/workflows/docker-build.yml)中实际发布的 `sha-` 标签 |
| 资源 | 2 核 CPU、4 GB 内存、1 个固定实例 |
| 网络 | 容器端口 `8000`，开启 HTTPS 访问 |
| 持久存储 | 挂载到 `/data`，可从 10 GiB 起步，按作品量调整 |
| 启动命令和参数 | 留空，使用镜像入口 |

在高级配置中添加以下环境变量。将示例域名替换为实际访问来源，只填写协议、域名和必要的端口，多个来源用英文逗号分隔。

```dotenv
PORT=8000
SMARTMERCH_RUNTIME_DIR=/data
SMARTMERCH_COOKIE_SECURE=1
SMARTMERCH_ALLOWED_ORIGINS=https://studio.example.com
```

## 模型配置

本地开发可参考[配置示例](../.env.example)，把需要的配置写入根目录 `.env`。线上使用平台环境变量，修改后重启服务。不要将密钥放入 `VITE_` 变量。单端口部署请保持 `VITE_API_BASE_URL` 未设置，避免构建产物指向开发机。

| 功能 | 配置 | 使用建议 |
| --- | --- | --- |
| 参考海报解析、AI 文案和翻译 | `AI_API_URL`、`AI_API_KEY`、`AI_MODEL` | 解析图片需要模型支持视觉输入 |
| 装饰规划 | `AI_TEXT_MODEL` | 可指定独立的文本模型 |
| 装饰图片 | `AI_IMAGE_MODEL`、`AI_IMAGE_API_URL`、`AI_IMAGE_API_KEY` | 单独指定图片模型。地址和密钥未填写时分别复用主服务配置，更换供应商时请同时指定两项 |
| 接口格式 | `AI_IMAGE_API_FORMAT` | 支持 `openai` 和 `dashscope`，留空时按地址和模型名推断 |
| 商品分割 | `PRODUCT_CUTOUT_MODEL`、`PRODUCT_CUTOUT_MAX_EDGE` | 默认 `isnet-general-use`，分割输入最长边默认 1024 像素，设为 0 可关闭缩放 |
| 装饰分割 | `DECORATION_REMBG_MODEL` | 可单独选择装饰去背景模型 |
| 预加载与线程 | `PRODUCT_CUTOUT_PRELOAD`、`OMP_NUM_THREADS` | Docker 镜像默认分别为 1 和 2，关闭预加载后首次处理可能更慢 |

使用外部服务时，商品图、参考图和文案可能发送给对应服务商。请确认素材可用于该用途。装饰生成失败或未通过验收时，对应槽位会留空。

## 上线检查

1. 访问 `/` 和 `/studio`，确认页面、字体和图片加载正常。
2. 查看 `/api/health`，确认 `status` 为 `ok`，容器内 `runtimeDirectory` 与持久卷路径一致。`copywriterAi` 和 `imageGeneration` 仅表示配置状态。`database` 对应可选 Supabase 集成，本地 SQLite 需通过保存与重开作品验证。
3. 使用固定模板生成海报，修改一行文字并导出 PNG。登录后保存，重启容器，再从 `/works` 打开同一作品并核对素材。
4. 启用了模型时，用可公开的测试图分别验证文案、参考图解析和装饰生成。公开访问前确认共享模板权限符合预期，当前所有登录用户均可修改和删除自建模板。
5. 切换版本或迁移数据前，先阅读[备份和回滚步骤](operations.md#备份与回滚)。
