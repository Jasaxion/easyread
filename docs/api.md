# 本机接口约定（给外部工具）

Zotero 插件、脚本等外部工具接入 EasyRead 时，只依赖本页列出的接口。这些接口保持兼容；不兼容的改动会把 API 版本加 1，并提前写进 CHANGELOG。本页没列的 `/api/*` 都是界面内部用的，随时可能改。

阅读器内部的引用导入沿用原有 PDF 导入与关联操作。有链接时使用 `ref`；只有引文时可用 `citation_text` 查找标题相符的论文。两种方式都用 `ref_id` 和 `fingerprint` 绑定原条目。引用导入默认仅入库；JSON 请求传 `translate: true` 或 PDF 上传传查询参数 `translate=1` 时，按当前翻译设置调度任务。

当前 API 版本：**1**（EasyRead 1.3.1 起）。

新增可选的版本化 `/api/v1` 与 `/mcp` 接入见[开放 API 与 MCP](open-api.md)。它们复用访问授权码（Bearer），默认关闭；下述旧接口及 Cookie / X-Token 约定保持兼容。

## 白板（浏览器内部接口）

`GET /api/p/<id>/whiteboard` 返回 `{board: null, library_id, preview}` 或 `{board: {schema: 1, revision, updated, scene}, library_id, preview}`；不存在时不会创建白板。`preview` 包含 `status=absent|pending|ready`、对应 `revision` 和就绪时的 `url`。沿用访问 Cookie、Host 检查，响应不缓存。

`GET /api/p/<id>/whiteboard/image?revision=<可选版本>` 返回当前保存版本的 PNG；没有白板返回 404，版本不匹配或预览尚未生成返回 409。不会将旧图作为最新场景返回。浏览器在打开白板和保存后空闲约 1.5 秒生成概览；API 读取不触发渲染或写盘。

`POST /api/p/<id>/whiteboard` 需要 `X-Token` 和 JSON 中与当前库一致的 `library_id`：

- `{action: "create", library_id}` 显式创建；已存在则返回原白板，不清空它。
- `{action: "save", library_id, revision, mutation, scene}` 保存已有白板；返回新 `revision`。`mutation` 是 8–100 位字母、数字、下划线或连字符的请求 ID。丢失确认后必须原样重试同一份场景与 ID。
- `{action: "delete", library_id, revision}` 删除白板及其预览，不删除文档或笔记。没有白板时幂等成功；有白板且版本不同返回 409。旧保存/预览请求不能重新创建白板。
- `{action: "preview", library_id, revision, image}` 上传这个已保存版本的 PNG 预览；`image` 是纯 Base64（非 data URL），至多 4 MiB、1600×1600 像素。版本检查后原子写入，过期上传返回 409，预览失败不影响场景保存。
- 文献不存在为 404，未授权/错误写令牌为 401/403；库身份或版本冲突为 409；字段、场景或链接无效为 400，过大的请求为 413。版本冲突没有强制覆盖接口。相同 mutation 与场景在最后一次已提交请求的重试中返回同一版本。

`scene` 包含 Excalidraw `elements`、持久化 `appState`、嵌入图片 `files` 和 `libraryItems`，总大小上限 32 MiB；不接受任意网页嵌入或危险链接。无需修改 `reader.json`，也不走笔记操作队列。AI/外部脚本可使用只读的 `/api/v1/documents/<id>/whiteboard` 和 `/whiteboard/image`，沿用开放 API 的 Bearer 授权码；不允许借此绕过浏览器写令牌来修改或删除白板。

## 研究空间（1.6，内部接口）

新的 `/workspaces` 页面及 `/api/workspaces` 接口独立于既有研究探索，继续使用访问 Cookie、Host 白名单与 POST `X-Token`，不改变公开 API v1。项目文件、原生 Agent 会话、文献关联、Git/归档与 LaTeX 编译约定见[研究空间 API](research-workspace-api.md)。项目专属 MCP 使用子进程 stdio，与默认关闭的公开 `/mcp` 独立。SSH 服务器管理使用 `/api/workspaces/servers`，创建项目可指定 `server_id`；远程项目沿用相同项目接口并在远端执行，连接失败不回退本地。详细环境校验、远程内嵌终端、完整文献 API 配置与断线边界见[远程研究空间](remote-workspaces.md)。

阅读器中回答批注、段落重译等任务提交后，浏览器查询 `/api/jobs?pid=` 时同一任务只保持一个在途 GET：前一次结束后正常等待 2 秒，失败时指数退避、最多 30 秒。网络失败不会自动重发创建任务的 POST，不暂停服务端执行或笔记保存。

## 任务通知摘要（浏览器内部接口）

`GET /api/research/v1/monitor` 保留原 `scope_id/tasks`，新增 `activities` 和当前写令牌 `token`。沿用访问 Cookie、Host 检查及不缓存策略；不需要预先请求 `/api/library`。轮询只复制当前 App 的内存摘要，不扫描文献库、不初始化研究空间、不读取会话历史、不调用模型或远端探测。

- `activities` 每项有 `kind: "activity"`、随机 `activity-…` ID、`activity_kind`、短 `title`、`state`、`stage_label/message`、Unix 秒数 `created/updated`、`acknowledged` 和同源应用 `url`；适用时带 `paper_id/project_id`、非负整数 `done/total`。不含提示词、对话正文、附件、模型配置或错误诊断全文。
- 状态为 `queued/running/waiting/completed/failed/cancelled/interrupted`。页数确认、原生会话待回应/等待外部工作/暂停为 waiting；Pi 收尾与重试仍为 running；论文部分失败为 failed。原生运行时存活不代表仍在执行任务。
- 覆盖论文预处理→翻译/原文整理、译图、回答批注/重译、BabelDOC、阅读器对话/全库问答/笔记助手/选文翻译、同步研究 AI 助手、已领取的候选摘要任务及本地研究空间会话。智能标注等原研究任务仍只在 `tasks` 中。BabelDOC 复用已有 PDF 不产生新任务。
- 只保留全部活动项与最多 30 个最近结束项，不是持久任务历史。论文、会话及候选摘要各显示最新一次执行；新执行使用新 ID 并重置确认状态。论文准备和翻译交接不拆成两项。服务重启后历史清空，已有论文恢复流程可重新报告活动/等待项；打开空闲会话不会补造完成通知。
- 会话链接为 `/workspaces?project=<id>`，不承诺定位某个会话。原生终端只在既有同步写入发生时可被观察；通知轮询不会触发同步。远端 SSH 工作者的会话不会自动汇总到本机通知，也不会为此增加远端轮询。

`POST /api/research/v1/activities/{id}/ack` 需要 `X-Token`，可提交 `{scope_id}`；与当前库不符、ID 不存在或任务尚未结束均返回 400。成功返回 `{task: <acknowledged 为 true 的摘要>}`，可重复确认。仅确认通知，不提供取消、重试或其他执行控制；这些操作仍在原任务入口完成。

## 问答图片（浏览器内部接口）

阅读器 `POST /api/p/<id>/chat` 以 NDJSON 返回回答。等待模型期间可收到 `{"heartbeat":true}`；它不属于回答正文。仅 `done` 确认回答已保存，`error` 表示失败；没有终止事件的断流不代表成功或失败，请通过 GET 查看原对话，不要自动重发 POST。

阅读器 `POST /api/p/<id>/chat`、全库问答 `POST /api/library/ask`、研究空间 `POST /api/workspaces/<pid>/sessions/<sid>/send` 与 `/steer` 接受可选 `images: ["data:image/png;base64,…"]`。支持 PNG/JPEG/WebP，每次最多 4 张，单张最多 8 MiB、合计最多 20 MiB；后端检查实际格式、像素数量并重新编码为 PNG，转存后仍受大小限制。不接受客户端文件路径代替图片。仅图片请求会补入解释图片的默认问题；是否能理解图片取决于所选模型。

全库问答与研究空间 send/steer 的 JSON 请求上限为 30 MiB；其他研究空间 JSON 接口维持原限制。研究空间原生 Goal 不接受图片，返回 400，前端保留草稿并提示改用普通执行。Codex App Server 使用 `localImage` 输入，Claude 使用 stdin 提示读取已验证图片文件，图片数据不进入命令行参数。研究空间已提交消息的 `images` 是项目相对路径 `chat-media/<随机 ID>.png`，通过现有 raw 接口读取、随项目归档保存；这些项目文件不会随删除单个会话自动删除。未写入会话记录且确定未获接收的附件会清理；原生 RPC 结果不确定时保留文件，避免删除可能仍在使用的附件。全库问答图片使用请求级临时目录，成功或失败后清理。

## PWA 浏览器内部约定

`GET /manifest.webmanifest`、`/sw.js`、`/pwa/shell/library`、`/pwa/shell/reader` 及安装图标公开可读，仅含应用代码和界面文案，不含文献或令牌。`sw.js` 必须保持可更新，不配置长期代理缓存。HTML 的 `X-EasyRead-Web-Build` 用于避免旧 Service Worker 混用新 HTML；更新不强制替换正在编辑的窗口。

界面内部 `/api/library`、`/api/p/<id>/state`、`/api/p/<id>/versions` 增加不透明 `library_id`，用于隔离设备缓存和待同步操作；其余 Cookie、X-Token 及 `/api/v1`、MCP 约定不变。Service Worker 不缓存 API 或重放写请求。

## 找到服务

EasyRead 运行时把地址写在数据目录的 `.server.json`（默认 `~/EasyRead/.server.json`，设置了 `EASYREAD_HOME` 时在那个目录下）：

```json
{ "url": "http://127.0.0.1:52341", "pid": 12345, "started": "2026-10-03T12:00:00Z" }
```

默认服务只监听 `127.0.0.1`，本机默认端口被占用时可能改用随机端口，不要写死。读到地址后先请求 `/api/version` 确认服务还活着、版本是否支持。

Docker / 远程部署可通过 `--host` / `--port` 或 `EASYREAD_HOST` / `EASYREAD_PORT` 显式配置监听地址和端口，命令行参数优先；显式端口被占用时启动失败，不会随机换端口。`EASYREAD_ALLOWED_HOSTS` 添加以逗号分隔的服务器 IP/域名白名单，本机名称默认允许。通配监听时 `.server.json` 仍记录容器/本机内部访问地址，外部客户端使用实际映射端口或代理地址。

`X-Token` 用来阻止跨站写入，不是登录凭证。主站可在“设置 → 访问保护”开启访问授权码；开启后包括 API 在内的请求都需要授权 Cookie。`POST /api/access/login` 提交 JSON `{"code":"…"}`，需匹配服务地址的 Origin 头，成功后保存响应的 HttpOnly Cookie；错误请求限流。终端与阅读器共用 8765 端口，不再使用 Basic 认证。健康检查 `/healthz` 不要求授权，其他数据接口无匿名豁免。授权设置和终端管理接口属内部接口，详见 [Docker 部署](docker.md)。

网页“设置 → 网络与代理”可配置持久化全局 HTTP/HTTPS 代理。保存经 `/api/system-proxy`，连通性测试经 `/api/system-proxy/test`；这些属于内部接口。配置影响新请求和新 CLI 调用，不会中断已运行任务。

## 问答 CLI 设置（内部接口）

Pi 使用 `engine=pi`，配置字段沿用 `command`、`model`（推荐 `provider/model-id`）、`reasoning_effort`、`timeout`。`GET /api/engines` 的 `models.pi` 提供本机 CLI 可见模型、原生默认与诊断；不会返回 `auth.json` 或 `models.json` 全文。Pi 问答模式与条目继承复用下述接口；自定义只允许 `read/grep/find/ls` 与 Skills，MCP/扩展仅在完整模式继承。Pi 没有内置沙箱或逐工具审批，详见 [Pi 设置与边界](qa-cli.md#pi-agent)。

`GET /api/engines` 的 `models.codex` 为翻译和问答提供模型名单：优先使用用户 Codex 配置中的 `model_catalog_json`，仅在未配置时读取 `models_cache.json`；模型仍按 `visibility=list` 过滤、按 `priority` 排序，并保留 `reasoning_levels` 和 `default_reasoning`。`?fresh=1` 重新检测时会重读目录，不调用模型。响应不包含原生配置全文或凭证。新增 `diagnostics` 仅返回来源/状态枚举（config、model_catalog_json、models_cache；ok、missing、unreadable、invalid、empty、filtered_empty）。没有可用目录条目时，可把配置中的默认型号作为 `source=configured_default` 候选；不混入旧缓存，也不调用服务商接口。Codex 输入框可手填 ID，留空跟随默认；候选不代表已验证可用。

`GET /api/chat/cli/{claude|codex|pi}` 返回问答能力配置、Skill 元数据和原生配置路径；`POST` 保存该 CLI 的独立问答配置。`POST /api/chat/cli/{engine}/skills/import` 接受 `filename` 与 `content_b64`，仅导入问答专用目录。写操作需要正常访问授权、`X-Token` 和同源 `Origin`。不会返回 CLI 原生配置内容或凭证。详见 [问答 CLI 设置](qa-cli.md)。

条目级端点为 `GET/POST /api/chat/cli/{engine}/models/{model_id}`（使用单独路径，旧服务不会误写共享默认值）。GET 返回原字段及 `model_id/model_name/inherit/defaults`；POST 接受完整策略或仅 `{"inherit":true}`。模型必须存在且 CLI 来源匹配，否则返回 404；同源/授权/X-Token 要求与共享端点一致。条目 Skill 导入可用其 `/skills/import` 子路径，文件仍按 CLI 共享，策略独立。通用 `/api/config` 不允许改写能力策略。

所有问答模式自动提供基础论文读取能力。GET 返回 `required_tools`，保存/执行时将这些工具并入 `allowed_tools`，空列表不能关闭基础读取。模式只控制额外资源；完整模式采用已授权的原生执行权限，无额外确认。Codex 问答默认免内置沙箱/免审批，旧 `sandbox` 字段仅兼容读取并规范化为 `inherit`，不再控制执行；没有 `disable_sandbox` 开关。翻译、非问答自动处理和研究空间不读取这套问答权限。

`POST /api/chat/models` 的内部 `append` 操作可原子补存一个尚未入列的旧翻译模型卡片，不改变默认问答或翻译配置，也不覆盖现存条目；冲突需重新打开设置。保存/删除模型列表时保留其他有效策略，清理已删除或已更换 CLI 类型的覆盖。

## 论文怎么标识

- **论文 id** = 原 PDF 完整 SHA-256 的前 12 位（小写十六进制）。同一个 PDF 重复导入得到同一个 id，不会建第二篇。
- **段落 id** 是 `paper.json` 里块的 `id`（如 `p3-2`、`eq4`、`fig2`），定下后不变，见 [data-format.md](data-format.md)。

## 接口

文献库的内部重试入口是 `POST /api/p/{id}/translate`。`{"failed":true}` 重试上次失败的部分，其中 `job.boundary_failed` 对应的页只补跨页句。`{"boundaries":true}` 继续处理已保存正文的待核对页界，也可用于任务取消后的续跑。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/version` | `{"api": 1, "version": "1.3.1"}`；`api` 是本页约定的版本，`version` 是应用版本 |
| GET | `/api/library` | 文献库列表 `items`（每篇的 `id`、标题、作者、DOI、进度、笔记数等）和写操作要用的 `token` |
| GET | `/api/p/<id>/answer-templates` | 返回三种内置回答方式的实际提示词，标准回答中的语言按当前论文解析 |
| POST | `/api/chat/templates` | 传 `action`（默认 `create`，也可 `update`、`delete`）与自建模板 `id`；新建、编辑另传 `name` 和 `prompt`。编辑、删除可附上操作前的模板 `previous` 来检查并发更改。返回更新后的 `answer_prompts` |
| POST | `/api/p/<id>/chat` | 阅读器流式问答。`answer_style` 可指定内置模式或自定义模板 ID。省略时继承当前对话，新对话取 `config.answer_prompts.default`。可选 `library_scope` 为 `{}`（全库）、`{"category":"…"}` 或 `{"papers":[…]}`。检索后返回 `sources` 和 `missing` 事件，并保存到该条回答。省略或传 null 使用当前论文 |
| POST | `/api/library/ask` | 传 `query`；自动检索可附 `category`，手动选文献则传 `papers` ID 数组。返回回答、来源、用量和未提供正文的所选论文 |
| POST | `/api/p/{id}/suggest-categories` | 用默认问答模型生成分类候选；若已有待审建议，返回该建议 |
| POST | `/api/p/{id}/review-categories` | 传建议 `id` 和确认的 `categories` 数组，空数组表示跳过 |
| POST | `/api/import?name=<文件名>&translate=0\|1` | 请求体是 PDF 原始字节，请求头带 `X-Token`。返回 `{"id", "new", "queued"}`；已有同一 PDF 时 `new` 为 false |
| GET | `/api/p/{id}/part/paper` | `{"data": paper.json, "version": …}`：标题、段落原文和译文 |
| GET | `/api/p/{id}/part/reader` | `{"data": reader.json, "version": …}`：划线、批注、整篇心得 |
| GET | `/api/p/{id}/part/discussion` | `{"data": discussion.json, "version": …}`：保存到页边的 AI 回答 |
| GET | `/api/p/{id}/export?format=epub` | 导出 EPUB 3.0（`application/epub+zip`），包含译文、原文、图表、划线与笔记。公式嵌入为 SVG，无法转换时保留 TeX 原文。不带 `format` 时导出离线 HTML（`mobile=1` 导出手机版） |
| GET | `/read/{id}` | 阅读页，可加 `#段落id` 定位 |
| GET | `/open?sha256=<完整 SHA-256>&block=<段落 id>` | 按指纹打开论文；也可用 `id=<论文 id>`。找到就跳到阅读页，找不到回文献库 |

`/api/p/{id}/state` 是阅读页自己用的：会把论文标记成"打开过"、触发补图，外部工具读数据请用上面的 `part/*`。

写操作（POST）都要带 `X-Token` 请求头，值从 `/api/library` 取；token 每次启动都会变。

### 浏览器静态资源缓存

`/web/*` 的静态文件返回弱 `ETag` 和 `Cache-Control: private, no-cache`：浏览器可以保存文件，但再次使用前须用 `If-None-Match` 核对，未变时返回无正文的 `304`。未带内容指纹的 vendor 文件同样需要核对，避免升级后混用新旧脚本。`HEAD` 返回对应响应头而不读取或发送文件正文。此策略不改变 API、论文文件、动态注入语言的页面（如 `/`、`/read/*`、`/web/tabs.html`）或流式响应；这些入口沿用原缓存策略。满足条件的打包静态文本（JS/CSS/JSON/SVG 等，1 KiB–4 MiB）可按 `Accept-Encoding` 返回 gzip，仅在压缩后更小时使用。返回 `Vary: Accept-Encoding`、独立的 gzip ETag 与实际编码长度；身份编码、禁止 gzip、Range 请求及不支持的媒体类型保持原样。HTML、API、论文文件、PDF、字体、图片及流式响应不进入此压缩路径。进程内表示缓存最多 128 项/8 MiB，每次仍核对当前打开文件的元数据，文件替换后失效。冷缓存 HEAD 保持原来的身份编码元数据，热缓存 HEAD 可描述已知 gzip 表示；两者均不读取或发送正文，匹配的 304 也不重新压缩。

### 浏览器后台导入（内部接口）

浏览器链接导入使用 `POST /api/import-tasks`，快速返回 `202 {"task": ...}`；抓取网页/PDF、归档资源在后台队列执行，不再让浏览器等待整次抓取。原 `/api/import-url`、`/api/import-arxiv` 的同步返回契约保留，开放 API/MCP 不变。

- 请求包含原导入参数 `ref/kind/translate/read/scope/model/target/translation_extra/pdf_export/pdf_output_dir`，以及 `request_id`（8–128 位字母、数字、下划线或连字符）。相同库、相同请求 ID 和相同参数返回同一任务；更改参数重用 ID 返回 409。浏览器还携带从查询接口取得的 `library_scope/library_id`，切库后拒绝重放旧请求。
- `GET /api/import-tasks` 返回 `scope_id/library_id/tasks`；`GET /api/import-tasks/{id}` 返回 `{"task": ...}`。任务也出现在既有研究任务监控中，摘要通过 `paper_id` 指向已保存文献，完成后附带 `existing/queued/paper_title` 便于界面区分已在库中的文献；完整结果在 `result` 中。
- `POST /api/import-tasks/{id}/{cancel|ack|retry}` 分别取消、确认通知、手动重试。重试返回新任务，并用 `retry_of` 关联来源；重复请求同一个来源的重试会返回同一子任务。没有自动重放。
- 状态为 `queued/running/cancelling/completed/failed/cancelled/interrupted`。完成只表示文献入库及后续工作已安排，不等于翻译/PDF 已生成。可选 PDF 启动失败时为 completed + partial，重试只重新安排 PDF，保留原模型和输出目录。
- 单 worker、最多 16 项未结束导入，满时返回 429。提交体上限 64 KiB。任务参数/状态写入 `.research-tasks` 后才确认接收；重启中断任务需用户检查文献库后手动重试。
- 取消排队项立即移出队列；执行中在抓取步骤之间协作取消。已保存文献不删除，交接给预处理/翻译后的任务不通过导入取消接口撤销，应在文献任务入口停止。所有接口沿用 Cookie 授权和写入 X-Token，不缓存 API 响应。

### 预处理与翻译预约（内部接口）

`POST /api/p/{id}/translate` 沿用原请求体和 `{"ok": true}` 返回。在纯预处理排队或运行时也可提交：保存翻译／原文整理的参数，优先准备这篇，准备完成后进入独立模型队列。已有翻译、原文整理或译图任务（含预约）时仍拒绝重复提交。准备失败不调用模型，修复原因后可重试。

`GET /api/library` 的 `items[].job` 新增 `phase=prepare|model` 和 `translate`。状态仍用 `queued/running`，结合 `phase` 区分等待预处理、正在预处理、等待模型、执行模型；`type` 保留请求类型。预处理默认单 worker，模型沿用 `paper_concurrency`。`POST /api/p/{id}/cancel` 取消该篇全部任务与预约；`POST /api/jobs/stop` 只撤销模型工作（含准备中的预约），预处理继续。取消不删除已生成的数据。

`POST /api/config` 接受布尔值 `auto_translate_after_prepare`（默认 false）：仅允许带有 `allow_auto_translate=true` 的准备任务在成功预处理后自动排队翻译；不扫描已完成历史任务，不覆盖明确 `translate=false` 的普通/公开导入。`items[].job.auto_translate_pending` 按当前配置计算，供“停止翻译”包含等待自动接续的任务；阅读页 `/state` 与 `/part/job` 同样返回该字段，`/versions` 提供实时值以刷新配置变化；同一摘要还提供 `allow_auto_translate/public_import`。停止模型任务会持久保存 `allow_auto_translate=false`，即使预处理继续、重启或重新开启设置也不会自动重启该请求。运行中的取消通过 `cancel_requested` 先持久化，恢复队列时不再执行该任务。`POST /api/p/{id}/prepare` 是明确的仅预处理重试，不继承自动翻译许可；旧任务缺少许可字段时也不自动翻译。

### 智能分类与单篇核对（内部接口）

智能分类使用内部接口 `POST /api/library/similar`。传主论文 ID `focus` 和选填备注 `note`，立即返回后台任务 `id`。默认问答模型分批比较 AI 目录中其他论文的标题和摘要。有备注时按备注筛选。通过 `GET /api/library/similar` 取回任务状态与推荐的论文 ID。失败时可向启动接口追加 `retry`（原任务 ID）从进度断点继续。搜索结果可带 `suggested_folder`。旧结果可用 `POST /api/library/similar/recommend` 传任务 `id` 和已有分类 `folders` 请求推荐名称。确认时向 `POST /api/library/similar/file` 传任务 `id`、文件夹名称 `folder` 及勾选的推荐论文 ID 列表 `papers`，主论文自动计入，同一请求可以安全重试。向 `POST /api/library/similar/delete` 传 `id` 可删除该查找记录，并取消尚未完成的查找。

单篇核对原文的内部接口 `POST /api/p/{id}/match-category` 接受 `rule`。返回状态为 `match` 时附可核对的 `quote`、`page` 和可用的 `anchor`，其余状态为 `no_match`、`no_source` 或 `excluded`。

## 桌面版打开链接

桌面版（1.3.1 起）注册了 `easyread://` 协议：

```
easyread://open?sha256=<完整 SHA-256>&block=<段落 id>
easyread://open?id=<论文 id>
```

点击后打开（或唤起）EasyRead 窗口并定位到该段落，参数含义同 `/open`。参数只接受字母、数字、`-`、`_`，其余内容会被忽略。没装桌面版时，用浏览器打开 `<url>/open?...` 效果相同。

## 数据格式

`part/*` 返回的 JSON 结构见 [data-format.md](data-format.md)。其中字段只会增加，不会改名或改含义；改了算不兼容，按上面的规则升 API 版本。

### 阅读字体与自动导入

`GET /api/fonts` 返回本机字体族名数组 `fonts`。文件夹的 `POST /api/migrate/scan` 返回 `watch`（未启用为 null）。`POST /api/migrate/watch` 接收绝对路径 `path`、布尔值 `enabled`，以及可选的 `link` 和 `keep_filename`。启用后会收取该目录已有和新增的完整 PDF，沿用普通分类；取消只停止监听。

`GET /api/library` 的每个项目文件夹在 `papers` 中列出已收录的论文 ID。`scan.state` 为 `scanning`（等待读取或确认文件已写完）、`ready`（本轮扫描完成）或 `error`（读取失败，`scan.message` 给出原因）。后续扫描成功会清除错误。

文献库通过 `POST /api/library/project-folder` 提交绝对路径 `path`、布尔值 `enabled`、可选的项目标识 `workspace` 和布尔值 `auto_translate`。同一项目可以更换或解除目录关联。开启自动翻译时，已存在的 PDF 只收录，之后新增且写入完整的 PDF 进入常规翻译队列。`GET /api/library` 的 `projects` 返回项目标识和开关状态。

传入可选的 `category`（文件夹名称）即可为该文件夹保存本地关联路径或独立开启 `auto_translate`（无本地路径时 `enabled: false, path: ""` 仅保存自动翻译规则）。当论文通过条目更新、智能归类或当前文件夹内导入新加入开启了 `auto_translate` 的文件夹时，未翻译的论文也会自动进入常规翻译队列。文件夹改名或删除时，`POST /api/library/project-category` 接收 `source` 和 `target` 更新规则，删除时传 `target: null`。

## 研究工作区内部接口

以下是随 PaperRead 功能迁入的界面内部接口，不改变上述公开 API v1 约定。所有 POST 仍要求 Host 白名单与 `X-Token`，沿用文献库切换保护。

| 前缀 / 路径 | 用途 |
| --- | --- |
| `/research`、`/web/tabs.html` | 研究工作区与多标签分屏页面 |
| `/api/research/v1` | Vault 设置、跨论文比较、提案审核、后台任务查询/取消/确认 |
| `/api/research/v2` | 论文发现、候选/阅读计划、路径、关键词与跨论文检索 |
| `/api/research/v2/paper/{id}/mindmap` | GET 读取已保存导图；POST 重新生成 |
| `/api/research/v2/paper/{id}/mindmap/save` | POST `{mermaid, revision, target, source_sha256}`，其中语言和来源身份取自 GET 导图结果；陈旧身份或版本不得覆盖较新编辑 |
| `/api/research/v2/paper/{id}/deep-analysis` | GET 读取深度报告；对应 `/tasks` 发起后台分析 |
| `/api/research/v2/milestones`、`/follows` | 研究里程碑和关注主题/作者；对应 `/delete` 删除 |
| `/api/research/v2/reminders/claim` | POST `{candidates:[{key,...}]}`，返回 `{claimed:[]}`，避免重复提醒 |
| `/api/research/v2/export/obsidian`、`/export/zip` | 结构化知识库导出；ZIP 不要求配置 Vault |
| `/api/research/v2/summary/save` | POST `{paper_key, summary_markdown, expected_updated?, expected_markdown?}` 编辑已保存摘要，返回 `{summary}` |
| `/api/research/v1/comparisons/{id}/export` | 显式将已接受的本地比较报告导出到 Vault |
| `/api/zotero/sync-config`、`/sync-preview`、`/sync` | 读取同步设置、预览和单向导入；启动时携带预览的 `library_token` 与显式重导入的 `selected` 指纹 |

研究任务的完成、取消、失败状态以 API 返回值为准；返回任务 ID 不表示结果已经生成。模型凭证复用现有模型配置，接口不会在导出里包含凭证。
