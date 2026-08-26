# 闲鱼商品草稿导入与人工确认发布

本文记录 `feat/import-xianyu-listing-draft` 分支新增的商品草稿与发布预填能力，供后续换电脑或继续迭代时快速接手。

## 能力边界

当前流程为：

1. 输入单个闲鱼商品链接，或输入店铺 URL 创建批量同步任务。
2. 店铺任务通过正常浏览器会话滚动读取可访问商品，再逐条复用单品导入链路。
3. 采集标题、描述、价格、图片、来源商品 ID，以及可获取的卖家和店铺信息。
4. 同时保存不可编辑的 `source_snapshot` 和可编辑的草稿字段。
5. 手动模式下编辑草稿并将状态改为 `ready`；自动模式可跳过此步骤。
6. 选择一个或多个 `ready` 草稿及闲鱼账号，创建发布批次，并选择发布方式。
7. `manual` 模式逐件预填后停留页面，由用户检查、点击发布并回到系统确认。
8. `automatic` 模式可并行打开并预填少量页面，但最终点击发布严格串行，确认上一件成功后才提交下一件。

只有用户明确选择 `automatic` 模式时系统才会点击最终发布按钮。系统不会绕过登录、验证码、风控或其他平台安全措施；遇到验证、登录失效、频率限制或无法确认发布成功时会停止批次、恢复尚未处理的草稿并报告错误。

## 关键设计

### 草稿模型

草稿状态包括：

- `draft`：已导入，仍在编辑。
- `ready`：内容已确认，可加入发布批次。
- `publishing`：已进入发布流程。
- `published`：已由用户手动发布并在系统中确认。
- `failed`：导入或发布流程失败。

`SourceListing` 是采集器的标准输出。店铺采集器只枚举商品 ID；`ShopImportService` 对每个商品调用 `ListingDraftService.import_from_url`，因此详情解析、来源快照、查重和建草稿都复用单品逻辑。同一平台和 `source_item_id` 有数据库唯一约束，再次同步会汇总为新增、已存在和失败。

店铺任务状态包括 `pending`、`running`、`completed`、`needs_attention` 和 `failed`，进度持久化为 `total/imported/skipped/failed`。登录失效或触发人工验证时任务进入 `needs_attention` 并停止，不继续请求。

店铺导入请求可携带 `publish_mode=automatic` 与目标账号。系统只把本次 `imported` 的新草稿直接加入自动发布批次，`skipped` 的既有商品不会重复发布。导入任务持久化 `publish_batch_id`，页面刷新后仍能继续查询发布进度。商品库在自动模式下允许批量选择 `draft/ready` 商品，并支持全选后逐项取消；人工模式仍只允许选择 `ready` 商品。

### 发布批次

批次模式包括 `manual` 与 `automatic`；自动执行状态包括 `idle`、`running`、`completed` 和 `needs_attention`。批次任务状态包括 `queued`、`preparing`、`awaiting_confirmation`、`published`、`skipped` 和 `failed`。

预填成功后任务进入 `awaiting_confirmation`。发布浏览器运行在独立的 Chrome/Chromium 进程中，应用结束自动化连接时不会关闭正在人工审核的窗口。失败、跳过或取消等不需要人工审核的路径仍会清理浏览器和临时资源。

自动模式不会进入人工确认状态，而是预填后点击发布并复用同一发布成功判定。默认并行预填 2 件（`AUTO_PUBLISH_PREPARE_CONCURRENCY`，最大 3），最终提交始终只有一个通道；两次提交默认固定等待 5 秒，可通过 `AUTO_PUBLISH_INTERVAL_SECONDS` 调整。任何验证或异常都会终止当前自动批次，不会加入随机化伪装、隐藏浏览器自动化或绕过平台限制。

浏览器会话以“租户 + 批次”隔离。图片下载限制为最多 9 张、单张最多 15 MB，默认仅允许闲鱼/淘宝 CDN 域名，并拒绝内网或本机地址。

## 主要代码位置

- `src/domain/models/listing_draft.py`：商品来源、草稿字段和状态。
- `src/services/listing_draft_service.py`：单品导入、查重、编辑和状态更新。
- `src/infrastructure/external/xianyu_listing_collector.py`：闲鱼单品采集适配器。
- `src/infrastructure/persistence/sqlite_listing_draft_repository.py`：草稿持久化。
- `src/domain/models/publish_batch.py`：发布批次及任务状态。
- `src/services/publish_batch_service.py`：预填、人工确认、跳过和取消的编排。
- `src/infrastructure/external/xianyu_publish_browser.py`：独立浏览器启动、登录态恢复、图片下载和发布页预填。
- `src/api/routes/listing_drafts.py`：草稿 API。
- `src/api/routes/publish_batches.py`：发布批次 API。
- `src/services/shop_import_service.py`：店铺任务编排与逐项汇总。
- `src/api/routes/shop_imports.py`：创建任务和查询进度 API。
- `web-ui/src/views/ListingDraftsView.vue`：商品库、草稿编辑和发布批次界面。

## API 概览

草稿：

- `POST /api/listing-drafts/import`
- `GET /api/listing-drafts`
- `GET /api/listing-drafts/{draft_id}`
- `PATCH /api/listing-drafts/{draft_id}`

发布批次：

- `POST /api/publish-batches`，请求体可传 `mode: "manual" | "automatic"`
- `GET /api/publish-batches/{batch_id}`
- `POST /api/publish-batches/{batch_id}/prepare-next`
- `POST /api/publish-batches/{batch_id}/jobs/{job_id}/confirm`
- `POST /api/publish-batches/{batch_id}/jobs/{job_id}/skip`
- `POST /api/publish-batches/{batch_id}/cancel`

店铺导入：

- `POST /api/shop-imports`，请求体支持 `url`、`publish_mode`、`publish_account_name`，返回 `202`。
- `GET /api/shop-imports/{batch_id}`，查询任务进度、汇总和逐项结果。

交互式接口文档可在后端启动后访问 `http://127.0.0.1:8000/docs`。

## 在另一台电脑继续开发

```bash
git clone https://github.com/JoshuaYang2001/ai-goofish-monitor.git
cd ai-goofish-monitor
git switch feat/import-xianyu-listing-draft
cp .env.example .env

python3 -m pip install -r requirements.txt
python3 -m playwright install chromium

cd web-ui
npm install
cd ..
```

按开发模式分别启动：

```bash
# 终端 1：后端
python3 -m src.app

# 终端 2：前端
cd web-ui
npm run dev
```

- 前端开发地址：`http://127.0.0.1:5173`
- 后端地址：`http://127.0.0.1:8000`
- 后端健康检查：`http://127.0.0.1:8000/health`

发布预填需要本机存在 Chrome/Chromium。默认会自动寻找常见安装位置；找不到时可在 `.env` 或系统环境中配置：

```bash
PUBLISH_BROWSER_EXECUTABLE_PATH=/absolute/path/to/chrome
```

## 本地数据迁移

Git 分支只包含代码，不包含运行数据。若另一台电脑需要继续使用现有草稿和账号，应停掉服务后单独迁移：

- `data/app.sqlite3`：草稿、发布批次和其他 SQLite 业务数据。
- `data/tenants/<tenant_id>/state/` 或当前 `ACCOUNT_STATE_DIR`：闲鱼账号登录态。
- 需要保留的 `images/`：发布流程下载的本地图片或其他运行图片。

账号登录态包含 Cookie 等敏感信息，必须通过可信的加密方式传输，不能提交到 Git、聊天记录或公开网盘。若不迁移登录态，可在新电脑的“账号管理”中重新导入。

复制 SQLite 数据库前应先停止两台电脑上的后端服务，避免数据库处于写入状态。不要合并两份 SQLite 文件；应选择一份完整数据库作为迁移源。

## 验证

```bash
python3 -m pytest
cd web-ui && npm run build
```

本次浏览器保留窗口修复另有针对性测试：

```bash
python3 -m pytest \
  tests/unit/test_publish_batch_service.py \
  tests/unit/test_xianyu_publish_browser.py \
  tests/integration/test_api_publish_batches.py
```

人工烟测重点：预填完成后闲鱼发布页应继续保持打开；应用不得自动点击发布；用户手动发布后，系统的“确认已发布”应能识别成功页面。

## 后续开发注意事项

- 闲鱼发布页选择器可能随页面更新而变化，修改时应保持“验证写入结果后才进入人工确认”的保护。
- 不要在应用关闭钩子中重新关闭 `manual_review` 浏览器进程，否则会破坏人工确认流程。
- 新增图片来源域名时使用 `PUBLISH_IMAGE_HOSTS` 明确配置，不要移除 SSRF 防护。
- 店铺只能导入当前登录会话正常可访问且页面实际加载出的商品；下架、隐藏或平台未返回的商品不会出现在任务中。
- 页面结构和闲鱼接口可能变化；如进入登录或验证页，应由用户正常完成验证后重新发起同步。
- 当前重新同步会创建新任务并自动跳过既有商品，不会覆盖用户已经编辑过的草稿。
