# SmartMerch 运维手册

[项目首页](../README.md) · [部署指南](deployment.md)

## 数据目录

`SMARTMERCH_RUNTIME_DIR` 在本地默认为 `backend/`，在镜像中默认为 `/data`。手动启动 Python 时，请在启动前将运行目录和并发数设置为进程环境变量。数据库和并发模块在 `api.py` 加载本地 `.env` 前就会读取配置，单独修改该文件可能导致数据分散到不同目录或并发配置未生效。

| 相对路径 | 内容 |
| --- | --- |
| `data/app.db` | SQLite 账号、登录会话和作品记录 |
| `works/` | 已保存作品引用的图片等资源 |
| `generated/templates/` | 自建模板及预览图 |
| `generated/` 的其他子目录 | 上传、抠图、生成结果和任务状态 |

备份或迁移整个实例时，先停止写入，再统一复制运行目录。恢复后登录检查作品能否重新编辑、模板能否生成。可选的 Supabase 集成用于任务和反馈元数据，`/api/health` 中的 `database` 表示这项集成的配置状态，不能据此判断本地 SQLite 是否可用。

## 备份与回滚

1. 记录当前镜像摘要、版本、挂载路径和配置来源。等待生成任务完成，暂停写入并停止服务，给持久卷创建快照或复制完整运行目录。备份应包含 SQLite 相关文件、图片、模板及隐藏文件。
2. 在隔离目录恢复一份备份，确认数据库和图片属于同一个时间点。使用测试账号登录并打开旧作品，确认素材齐全。
3. 更新时沿用原有持久卷和域名，选择已发布的固定镜像标签。Sealos 可在原应用中使用「变更」，Railway 使用对应部署版本。执行[上线检查](deployment.md#上线检查)。
4. 更新失败时先暂停写入，保留故障现场副本，再切回上个镜像。若数据结构已不兼容，将更新前的快照恢复到独立卷后再切换。恢复快照会丢失快照之后的写入，切换前先核对新增作品。

## 单个账号及作品迁移

普通部署无需迁移密钥。如果已有配套的加密包 `backend/bootstrap/account_bundle.smenc`，可在首次部署时注入 `SMARTMERCH_ACCOUNT_BUNDLE_KEY`。启动后检查 `/api/health` 中的 `accountBootstrap.imported` 和 `accountBootstrap.works`。成功后服务会在运行目录写入 `data/.account_bootstrap.json`，同一包不会重复导入，确认无误后可移除密钥。

手动迁移时，在仓库根目录导出指定账号。以下示例假设本地使用默认运行目录，请将邮箱换成实际账号。

```powershell
.\.venv\Scripts\python.exe backend\scripts\account_migration.py export --runtime backend --email user@example.com --output "$env:TEMP\smartmerch-account.zip"
```

压缩包包含密码哈希和私有作品素材。通过可信渠道将其传至目标容器的 `/tmp/smartmerch-account.zip`，在 `/app` 下先演练，核对结果后再执行导入和校验。

```bash
python backend/scripts/account_migration.py import --runtime /data --bundle /tmp/smartmerch-account.zip --dry-run
python backend/scripts/account_migration.py import --runtime /data --bundle /tmp/smartmerch-account.zip
python backend/scripts/account_migration.py verify --runtime /data --bundle /tmp/smartmerch-account.zip --email user@example.com
```

导入前脚本会备份目标数据库。登录会话不会随账号迁移，请使用原账号重新登录。验证完成后清理临时压缩包。



## 故障排查

| 现象 | 处理方法 |
| --- | --- |
| 自动抠图超时 | 浏览器最多等待 90 秒，超时后保留原图。先检查模型下载和服务日志，再点击「重新抠图」。重试会重新上传，之前的推理可能仍在运行。可查看 `/api/cutout` 的 `Server-Timing` 响应头定位耗时 |
| 刷新后看不到图片 | 检查是否仍在原浏览器会话、是否更换主机名，以及服务器上的图片是否仍存在。临时任务依赖资源 Cookie，已保存作品需要登录原账号 |
| 模板生成进度中断 | 单次查询最多等待 30 秒，整个轮询最多 15 分钟。连接异常会自动重试，仍失败时优先点击「继续查询」，避免重复生成 |
| 生成队列已满 | 异步模板任务每个进程默认同时运行 2 个，可调范围为 1–8，另有 8 个等待名额。收到 HTTP 503 和 `Retry-After: 10` 时，等待 10 秒再试 |

多进程部署需共享运行目录。生成进程每 15 秒更新任务文件，其他进程读取排队或运行中的任务时，超过 90 秒未更新会判定任务中断。确认任务已中断后再重新生成。


## 任务容量与日志

- `TEMPLATE_GENERATION_MAX_CONCURRENCY` 只控制每个进程的异步模板生成并发。启动前设置，默认 2，范围 1–8。另有 8 个等待名额。容量不足时先结合内存和耗时判断是否适合提高并发。
- 多进程必须共享同一个运行目录。任务文件位于 `generated/template_jobs/<job_id>/generation_job.json`。完成的任务在进程内最多缓存 64 条，约 10 分钟后清理。缓存清理不会删除磁盘结果。
- 运行 `docker logs --tail 200 smartmerch` 查看近期容器日志。抠图可查找 `cutout job=` 和 `stages_ms`，对应耗时不含客户端上传与进入处理函数前的排队时间。
- 进度查询依赖原资源会话。停止浏览器轮询不会取消服务器上的生成。排查时不要直接清空 `generated/`，其中还包含自建模板和未完成任务。
