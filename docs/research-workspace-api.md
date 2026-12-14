# 研究空间内部 API（1.6）

[用户指南](research-workspaces.md) · [数据格式](data-format.md)

这些是随研究空间界面迭代的内部接口，不属于稳定开放 API v1。前缀为 `/api/workspaces`，下文 `/{id}` 是不可更改的项目 ID。所有请求通过原有 Host/访问 Cookie 保护，POST 还需要 `X-Token`。JSON 返回错误为 `{error,code?}`，文件冲突为 HTTP 409，越界/链接访问为 403，缺失资源为 404。不得自动重试 AI send、Git 写入或文件写入。服务重启后重新获取 token。

## SSH 服务器与远程分发

服务器接口沿用相同的 Host/Cookie/POST token 保护。SSH 从部署服务账号发起，不使用浏览器电脑的配置。配置仅接受 `name/host/port/user/workspace/identity_file/python`，不接受密码、私钥内容、任意 SSH 参数或 CLI 凭据。

`name/host/workspace` 必填；`host` 可为服务账号可信 `~/.ssh/config` 的 Host 别名、主机名或 IP，OpenSSH 原生解析 HostName/User/Port/IdentityFile/ProxyJump。省略 `user` / `identity_file` 或传 `""` 时继承配置；`port` 省略、`null` 或 `""` 规范化为 `null` 并继承配置，否则必须是 1–65535 的整数。已有显式用户/端口保持有效，update 省略字段不会清除旧值。显式密钥优先并启用 IdentitiesOnly，但仍遵循 OpenSSH 的 IdentityFile 追加语义。`python` 默认 `python3`，推荐填安装匹配 EasyRead 的 venv 绝对路径。目标严格指纹/非交互选项不会自动传播到跳板子进程，跳板条目须由用户同样配置；连接禁用继承的控制 socket、持久化、RemoteCommand 和脱离/替换 worker 生命周期的选项。

| 方法 / 后缀 | 请求 / 返回 |
| --- | --- |
| GET `/servers` | `{servers,ssh_available}`；本地配置和连接状态，不主动连接所有服务器 |
| POST `/servers/create` | 连接字段 → `{server}`；允许保存尚未就绪的配置，不自动安装软件 |
| POST `/servers/{sid}/update` | 连接字段 → `{server}`；引用中的服务器不能改变执行目标 |
| POST `/servers/{sid}/delete` | `{}`；存在项目引用时拒绝，仅移除配置 |
| POST `/servers/{sid}/check` | `{engine:codex\|claude\|pi}` → `{ok,checks:[{name,ok,required,message,stage?,code?,installed?,path?}],configured_python,code?,capabilities?,checked_at,...}`；诊断不合格返回 `ok:false`，不是创建许可 |
| POST `/servers/{sid}/disconnect` | `{}`；活动任务时拒绝，成功后暂停自动重连 |
| POST `/servers/{sid}/connect` | `{}`；明确恢复连接，不重放任何项目变更 |
| GET `/servers/setup-script` | 下载可审阅的安装指导/检查 shell 脚本，不含凭据 |

检查报告中的 `stage` 区分 `connection`（SSH）、`worker`（Python/worker）、`installation`（依赖/可执行文件发现）与 `execution`（版本命令可运行）。工具的 `installed:true,ok:false` 表示已找到但执行或支持版本验证失败；未找到为 `installed:false`。SSH 启动失败保留顶层和检查项 `code`：`remote_ssh_client`、`remote_dns`、`remote_network`、`remote_host_key`、`remote_auth`、`remote_python`、`remote_worker_missing`、`remote_dependencies`、`remote_protocol`、`remote_busy`、`remote_start_timeout` 或 `remote_worker_failed`；通过 stdlib 引导在导入 worker 依赖之前报告缺失安装。只返回固定、限长说明，不反射 SSH/代理日志或导入异常。后续失联仍用 `remote_unavailable`，响应丢失时不推断写操作未执行。检查不会安装软件、登录 Agent 或验证提供商额度。

`POST /create` 增加可选 `server_id`。不传时保持本地行为；传入时必须新鲜验证远端环境，并在远端完成初始化。远程项目包含 `remote:{server_id,server_name,...}`，`GET /{id}` 返回远端 `workspace_root` 与该环境的 `capabilities`。列表保留离线项目引用，不因远端不可用静默消失。

项目路由仍为 `/{id}/...`。在任何本地目录或 Agent 调用之前解析执行目标；失联返回错误，不回退本地。原始上传/下载、Range/HEAD、会话游标和图片 JSON 沿用现有语义。文件/会话写入**从不自动重试**；丢失响应可能表示远端已执行，客户端必须先核对状态。主动断开以 `remote_disconnected` 拒绝后续自动请求；只允许显式 connect 恢复。

远端 `capabilities.linked_papers.mode` 为 `native_api`：文献候选仍来自部署机库，link/unlink 只同步当前项目的文献 ID，并在远端 `.easyread-papers.json` 提供引用清单，不复制正文或限制全文 API 权限。用户自行在远端原生 CLI 配置现有 `/api/v1` 或 `/mcp` 与完整访问授权码；所有现有全库读取和导入权限保留，不新增项目令牌或自动 API 代理。远程 Codex/Claude 不再自动注入快照 MCP，旧快照文件保留但不是默认实时来源。

远程 terminal 沿用 `/{id}/sessions/{sid}/terminal` 与同源 `/workspace-terminal/<opaque-key>/...`。部署与远端均需 `EASYREAD_TERMINAL=1`，只要求远端有 ttyd。代理固定绑定 server/project/session/连接实例和浏览器访问会话；WebSocket 校验 Origin、保持 ttyd 子协议与输入/resize 字节，接入不能隐式启动会话。注销、停止和连接关闭按既有终端生命周期回收对应进程，不影响其他会话。远端导出不包含 SSH 配置；导入仍创建新的本地身份，不接受归档提供的远程目标。详见[远程运行说明](remote-workspaces.md)。

## 项目和文件

| 方法 / 后缀 | 请求 / 返回 |
| --- | --- |
| GET `/`（即前缀本身） | 可选 `?q=` 名称/简介检索；`{projects,capabilities,library_id,token}`。能力探测不调用模型 |
| POST `/create` | `{name,description,engine:codex\|claude\|pi,server_id?}` → `{project}`；初始化说明文件、Git 与可用的 Beads，错误在 `initialization` 显示 |
| GET `/{id}` | `{project,workspace_root}`；后者是已授权的项目绝对路径，用于准确解析 AI 文件链接 |
| POST `/{id}/opened` | `{}` → `{last_opened}`；服务器记录成功进入项目的时间，不接受客户端时间戳，不改 `updated`；SSH 项目只更新部署端访问记录，不启动 SSH/Agent |
| POST `/{id}/update` | `{name?,description?}` → `{project}`，不改变目录 |
| POST `/{id}/delete` | `{}` → `{ok}`；运行中任务需先停止 |
| GET `/{id}/tree?path=&depth=1` | `depth=1` 仅读取所选目录的直接子项；省略 depth 保留旧版递归接口。空 path 为项目根；或 `latex-workspace` 等子目录；`{entries:[{path,name,kind,size,version}],version}`，路径相对项目根 |
| GET `/{id}/file?path=` | `{path,version,binary,mime,size,content?}`；文本编辑上限 8 MiB |
| GET `/{id}/raw?path=` | 原始字节；PDF/安全栅格图像可预览，HTML/SVG 等主动内容作为附件，不作为同源页面运行 |
| POST `/{id}/files/create` | `{path,kind:file\|directory,content?}`，目标必须不存在 |
| POST `/{id}/files/write` | `{path,content,version}`，必须携带原内容版本。409 时保留浏览器草稿、读取最新版本或另存副本 |
| POST `/{id}/files/move` | `{path,destination}`，用于移动/重命名，目标必须不存在 |
| POST `/{id}/files/delete` | `{path}`；删除目录递归生效，前端需明确确认 |
| POST `/{id}/files/upload?path=` | 请求体为原始字节，最大 200 MiB；不静默覆盖已有文件 |

SSH 项目的 `GET /{id}/papers?linked_only=1` 从远端项目的 `.easyread-papers.json` 读取 ID，在部署端解析标题。缺少清单的旧项目使用原元数据；格式错误报错且不覆盖文件。在支持的系统上，完整响应附 `version`；下次带上 `if_version`，若 ID 顺序及本地摘要来源未变，返回 `{unchanged:true,version}`，不重新解析正文。

项目列表按 `last_opened` 排序，无记录时回退到 `created`（兼容旧数据再回退 `updated`），比较时解析时区。只有成功加载并进入前台的项目页面发送一次 `opened`；切回已加载项目标签也记录，后台轮询及失败载入不记录。SSH worker 返回的项目快照不会覆盖部署端 `last_opened`。这里的 `updated` 保留原项目元数据更新时间含义，不代表全部文件的修改时间。

文件/文件树读取支持可选的性能提示：`/file?path=&if_stamp=` 和 `/tree?path=&if_version=`。普通请求仍返回完整原有数据；匹配时返回 HTTP 200 JSON `{unchanged:true,stamp|version,path?}`，保持认证与 `no-store`，不是 HTTP 304 或公共缓存。文件完整响应可附 `stamp`，它来自已验证的文件描述符元数据，只有读前/读后稳定才可复用；Windows 不提供或采纳 stat-only 提示，保留完整读取以兼容其创建时间语义。草稿未接纳远端版本时不复用远端 stamp，保存仍只使用内容 SHA。`/file` 超过文本预览上限时分块计算完整 SHA，不把整个二进制文件一次装入内存；200 MiB 文件上限、路径边界和修改检测不变。新界面始终使用 `depth=1`，只刷新根目录及当前可见的已展开目录，隐藏文件仍可展开。`if_version` 区分目录和深度；单层读取不会访问未展开的子目录，单个目录仍有 15,000 项保护上限，超限返回 413，不会静默截断。子目录错误在该目录旁显示，不阻止其他文件夹或已打开文件使用。

树 `version` 用于外部变更提示，不是文件写入令牌。写入使用 `/file` 的内容版本。隐藏文件和配置可管理；符号链接在树中显示但不能跟随。工作目录不是对完全权限 Agent 的系统沙箱。

## 文献、会话和 Git

| 方法 / 后缀 | 请求 / 返回 |
| --- | --- |
| GET `/{id}/papers?q=` | 默认仍返回 `{linked,available}`，用于候选搜索；侧栏可传 `linked_only=1`，仅读取已关联论文，`available=[]`，不扫描候选文献；不存在的引用保留并标记 missing |
| POST `/{id}/papers/link`、`/papers/unlink` | `{document_id}`；本地与远程均只更改引用，远端另保存 ID 清单，不复制或删除源文献 |
| GET `/{id}/models?engine=codex\|claude\|pi` | `{engine,default,models:[{id,name,description?,source,reasoning_levels?,default_reasoning?}],reasoning_levels,configured_reasoning,source,installed,warning?}`；`refresh=1` 请求刷新，受缓存/并发/超时限制。仅目录元数据，不启动模型对话；不返回配置路径、服务地址或凭据 |
| GET `/{id}/sessions` | `{sessions,engines,capabilities,runtime}`，列表仅返回摘要，不含 messages/events；能力在 `capabilities.engines`，不会启动 Agent |
| POST `/{id}/sessions/create` | `{engine,title?,model?,reasoning_effort?,native_id?}` → `{session}`，恢复 ID 必须属于本项目；强度空字符串表示跟随 CLI 默认 |
| POST `/{id}/sessions/{sid}/settings` | `{model?,reasoning_effort?}` → 近期快照；只更新无活动工作的会话，保留原生 ID/历史，遗漏字段保持不变。活动轮次、后台任务、队列、待回复、终端占用或仍保留的活动目标返回 409 |
| GET `/{id}/sessions/{sid}` | `{session,cursor,history_before,has_more}`；近期快照最多 40 条消息/200 条事件，包含 pending_requests 和原生目标/运行状态 |
| GET `/{id}/sessions/{sid}/updates?after=&limit=100` | 摘要、pending_requests、消息 upsert 与追加事件；返回 next_cursor/has_more，reset=true 时重新读取快照 |
| GET `/{id}/sessions/{sid}/history?before=&limit=40` | 读取较早消息与事件，返回 history_before/has_more；消息按 id、事件按 seq 去重 |
| POST `/{id}/sessions/{sid}/send` | `{message,files?:[相对路径],images?,mode?:chat\|goal}` → 近期快照；Pi 另返回异步提交回执；默认普通执行，Skills/插件不依赖 Goal。最多 32 个现有项目文件，作为路径上下文，不复制文件内容；同一原生会话不能重复启动活动轮次 |
| POST `/{id}/sessions/{sid}/goal` | `{action:set\|pause\|resume\|clear,objective?}`；原生可选目标，不模拟连续发送“继续” |
| POST `/{id}/sessions/{sid}/steer` | `{message,files?,images?,expected_turn_id,generation?}`；追加到观察到的当前执行，过期返回 409，不另开一轮 |
| POST `/{id}/sessions/{sid}/follow-up` | Pi：`{message,files?,images?,generation?}`；原生忙时入队，若收尾抢先完成则在同一会话开始后续执行 |
| POST `/{id}/sessions/{sid}/queue/clear` | Pi：`{}`；只清除尚未投递的原生队列，不停止当前执行，不重发 |
| POST `/{id}/sessions/{sid}/commands` | `{}` → `{commands:[{name,description,source}],controls,adapter}`；按需启动/查询原生目录，不调用模型，不公开 Skill 正文或路径 |
| POST `/{id}/sessions/{sid}/command` | Pi：`{command:"compact",arguments?:string}`；使用原生上下文压缩 |
| POST `/{id}/sessions/{sid}/respond` | `{request_id,generation,answers?,decision?,values?}`；Pi 使用 `confirmed:boolean`、`value:string` 或 `cancelled:true`。仅回复当前实例的有效请求 |
| POST `/{id}/sessions/{sid}/cancel` | `{}`，停止本会话任务，保留已保存记录 |
| POST `/{id}/sessions/{sid}/rename` | `{title}` |
| POST `/{id}/sessions/{sid}/delete` | `{}`，删除项目会话记录；运行中先停止 |
| POST `/{id}/sessions/{sid}/terminal` | `{}` → `{url,...}`，受访问会话保护的原生 CLI 终端，需要 ttyd；当前授权已有的终端直接复用 URL，不重启。UI 同源 iframe 嵌入并在切回 GUI 时保留连接，明确停止仍用 `/cancel` |
| GET `/{id}/git` | `{branch,status,remotes}` |
| POST `/{id}/git` | `{action:status\|commit\|remote\|pull\|push,message?,url?}`；提交需 message，设置 origin 需 url，pull 只 ff-only，无强推 |

`reasoning_effort` 为短字符串标识：Codex 优先校验模型已公布档位，未知模型使用引擎候选且保留模型端最终校验；Claude 支持 low/medium/high/xhigh/max。字段保存在会话摘要中，旧会话缺失时视为继承。Codex 使用线程配置和 TUI `-c model_reasoning_effort=...`，Claude 使用 `--effort`，均不修改共享配置。恢复已有 Codex 对话时空设置必须从原生 `config/read`/`model/list` 解析实际默认再显式应用；不能以省略参数保留旧覆盖，也不能传 null。无法解析默认时返回 defaults_unavailable，用户可选择明确型号/强度。

### Pi RPC 回执与生命周期

Pi 1.6+ 使用 `adapter:"pi_rpc"`，能力包括 `steer/follow_up/commands/compact/user_input`；`startup_user_input:false`，`goal:false`，Pi `/goal` 仍由原生扩展处理。Codex 可通过原生 `skills/list` 提供 Skill 目录；Claude exec 不提供虚构的对应能力。

会话读取可显式使用 `compact=1`，默认响应不变：`GET /{id}/sessions?compact=1` 省略列表摘要中的 `pending_inputs` 正文，仍返回状态、计数、警告和能力；选中会话的快照保留全部回执。`GET /{id}/sessions/{sid}/updates?after=&compact=1` 仅在持久 cursor 没有变化时返回 `{unchanged:true,session:{id,terminal_open},messages:[],events:[],next_cursor,has_more:false}`。客户端合并这个实时终端状态，但必须保留未返回的历史、回执和待答请求；状态变化或 cursor 重置仍返回原完整增量格式。它不是 HTTP 缓存，也不表示任务完成或输入已接受。

Pi 快照和摘要附 `runtime_release_confirmed`：只有当前 generation 的释放记录匹配时为 true；它本身不解除其他占用、待答请求或核对要求。

Pi 提交可先返回 `{submission:{id,status:"submitting"},session,...}`，只表示本地意图已持久化，不是原生或模型已接受。通过快照/updates 读取 `pending_inputs:[{id,turn_id,kind,message,files?,images?,status,error?,error_code?,retired?}]`、`pending_input_count`、`submission_pending` 和 `native_queue:{steering,follow_up}`。状态为 `submitting/accepted/queued/delivered/handled/failed/unknown/cleared`；确认写入前拒绝为 `failed`，结果不确定为 `unknown`，均不自动重发。显式 Stop 确认该 generation 释放后，可将 unknown 回执标为 retired，但原始消息/附件及未知结果记录保留。

`runtime_state` 与工作状态分离：`agent_end`、`message_end` 或 `get_state.isStreaming=false` 不单独宣布完成，原生 `agent_settled` 才结束执行。`runtime_phase` 可为 `starting/submitting/running/retrying/compacting/settling/waiting_user/idle/interrupted`。`active_turn_id` 是稳定的运行/steer 校验令牌；`active_display_turn_id` 和消息/工具的 `turn_id` 是按实际投递关联的展示轮次，不可混用。

Pi 待回复卡片使用 `kind:"pi_ui"`、`method:select|confirm|input|editor`、原生 `id/generation` 和对应 `title/message/options/placeholder/prefill`。答复与 Stop 不被未完成的提交确认阻塞。Pi 1.6 启动钩子对话返回 `startup_ui_unsupported`；卡片为 `expired:true,unsupported:true,is_blocking:false` 并附明确错误，不发送伪成功答复。

启动前持久化 generation 预留，只有确认退出或确认未生成进程才记录 `runtime_released_generation`。异常重启后，未确认释放且不再拥有句柄的 Pi generation 即使上次会话 idle 也阻止 GUI/TUI 新写入，返回 `reconciliation_required`；需操作者核对旧进程和原生记录，不猜 PID，也没有强行解除占用的 API。

Pi 会话摘要、详情和 updates 可附带 `native_sync_warning:{code,message}`。这是对应原生记录的读取/同步警告，不覆盖已有 `error/state/reconciliation_required`。正常读取会重试同一原生身份的只读校验；成功后只清除此警告。未解决时该会话的新 send/terminal 返回 409 `reconciliation_required`，已有终端访问及停止操作仍可使用。一个已停止的坏会话不会阻塞健康会话；仍活跃且身份未知的同引擎写入方继续返回保守的 409 `conflict`。

合法的 Pi `bashExecution` 等非聊天记录不要求 `content`。聊天只投影公开 user/assistant 文本，原生文件/导出保留其他完整记录；进行中尾行可使用完整前缀显示，但严格续聊/导入不接收半条记录。恢复不删除原始文件、不猜测新的原生 ID、不自动重发任务。

终端配色直接跟随页面 `data-theme` 的明暗状态，旧 `easyread-terminal-theme` 偏好不再参与选择。通过既有 ttyd 的 xterm options 实时更新，不新增配置接口、不写独立配色偏好或启动终端进程。移动端纵向触摸经 xterm 原生 wheel 通道处理，保留既有 WebSocket 协议；不改写 Agent 真彩色主题、重置终端或重放输入。

增量轮询不启动运行实例。`state` 区分 running、waiting_user、waiting_external、paused、completed、interrupted 等；`runtime_state` 独立表示实例是否已回收。运行实例可能按能力给出更准确的 `session.capabilities`，优先于安装级能力探测。状态变化和问题的产生/解决也推进游标，不要求有新文本。

请求 ID 必须保留原生字符串/数字类型，并携带 generation；不重用重启前的待回答句柄。问题使用 `{answers:{question_id:{answers:[字符串]}}}`；审批仅允许显式 `accept`/`decline`，不接受客户端指定更广的权限。MCP 表单使用 `values`，只接受已支持且校验通过的基础 schema，其他流程可拒绝。未经验证的请求不得自动接受。

429 表示容量已满，不代表请求进入持久队列；不要自动重提发送。RPC 结果不确定或服务重启时显示 reconciliation_required，需核对已有实验/结果并明确停止或恢复。普通执行与 Goal 均独立于页面生命周期，但不保证独立于 EasyRead 后端或原生进程退出。

原生会话独立于原有阅读器 chat.json；研究空间采用用户明确要求的完全权限，不修改阅读/翻译策略。项目 MCP 通过私有 stdio 子进程提供文献搜索、正文、笔记、批注和当前项目关联操作，不需要把公开 API Bearer 密钥写进项目。CLI 登录/原生配置由服务账号管理。

Git 管理动作禁用 hooks、自定义过滤器和不安全配置；不执行导入配置中的自定义命令。网络操作只在显式 pull/push 后发生。远程支持 HTTPS、SSH 和显式绝对本地路径（离线 bare 仓库），不支持 `ext::` 等 helper 协议。

## Beads 任务面板

| 方法 / 后缀 | 请求 / 返回 |
| --- | --- |
| GET `/{id}/beads` | `{issues,ready_ids,blocked_ids,truncated}`，包含已关闭任务；最多 1000 条，超限明确标记，不使用 bd 默认 50 条的静默截断 |
| GET `/{id}/beads/show?id=<issue-id>` | `{issue,comments}`；issue 含原生依赖/被依赖记录与 `revision` |
| POST `/{id}/beads/create` | `{title,description?,issue_type?,priority?,assignee?,labels?:[]}` → `{issue}` |
| POST `/{id}/beads/update` | `{id,expected_revision,title?,description?,issue_type?,priority?,assignee?,labels?:[],status?}` → `{ok,issue:{id}}`，客户端另行读取详情；labels 空数组清空标签 |
| POST `/{id}/beads/comment` | `{id,text}` → `{ok}`，仅追加评论 |
| POST `/{id}/beads/dependency` | `{id,depends_on,remove?:bool}` → `{ok}`；仅管理本项目的 `blocks` 依赖，循环由原生 bd 拒绝 |

所有调用保持原有 Cookie/Host 保护与 POST token 校验，并持有当前项目锁。ID 必须精确存在于当前项目，不接受短 ID、路径或跨项目回退。参数使用 argv，不执行 shell。列表/详情使用 `--readonly`；不写 JSONL 或直接操作数据库。写入以 `EasyRead` 为 actor，不使用 `--force`，保留原生归属、阻塞和循环检查。单次更新只执行一个原生变更命令，后续详情读取失败不会导致变更自动重试。

`expected_revision` 是**写入前检查**：观察到过期详情返回 409 `beads_conflict`，客户端保留输入并提示重载。在 bd 1.4.0 上，包含非标签字段变更的 `update` 及 `close`/`reopen` 还会附带原生 `--if-revision` 原子校验（冲突退出码 13 同样映射为 409 `beads_conflict`）；纯标签更新与 bd 1.3.x 仍依赖写入前检查。尽量避免 GUI 与 Agent 同时修改同一任务。

只读操作的 bd 版本探测使用最多 8 项、60 秒的缓存，并核对可执行文件身份/大小/时间；写操作仍每次重新探测。项目安全校验和原生数据查询不缓存，不改变就绪/依赖语义或外部修改可见性。

兼容范围为官方 bd **1.3.1–1.3.4** 与 **1.4.0** 的项目内 `embedded` 布局（`.beads/embeddeddolt/<database>`）；完整发行固定 1.4.0。CLI 继承环境经过白名单隔离，使用临时 HOME/XDG，固定数据库选择，禁用 hooks、自动导入/导出/备份/推送与遥测。拒绝 Beads/Git 链接与特殊文件、redirect、routes.jsonl、.env、外部/服务器数据库、Git includes/filters/自定义命令及不支持的配置。Beads YAML 仅接受默认注释与简单标量 `issue-prefix/actor/json/no-hooks/no-push`，复杂配置需通过原生 bd 管理；不自动改写用户配置。

常见错误：503 `beads_unavailable`、409 `beads_uninitialized` / `beads_unsafe_config` / `beads_version` / `beads_command_failed`、404 `beads_issue_not_found`、408 `beads_timeout`、413 `beads_output_limit`。每个 CLI 命令最多 25 秒，每个输出流最多 4 MiB。版本标记与 CLI 不一致时拒绝 GUI 写入，要求用户备份并显式处理升级；适配器不调用初始化或迁移命令，但原生写操作仍有上游自身的存储维护行为。上述边界不是对同账号恶意原生进程的操作系统沙箱。

## 项目归档

- GET `/{id}/export` 下载 `.easyread.zip`；POST `/import` 接受原始 ZIP，返回 `{project}`。
- 归档包含项目文件（含隐藏文件、空目录、执行权限、Git 和 Beads 数据）、元数据、关联 ID、聊天及项目拥有的原生会话状态；宿主登录凭据与无关会话不导出，关联文献本体不复制。
- 导入前完整验证路径、类型、重复项、条目数与解压大小；不支持链接/特殊文件/加密 ZIP。上传上限 200 MiB，解压上限 512 MiB、50,000 条目。更大工程请使用文件系统备份与 Git。
- 导入分配新随机 ID，任何导入文件在此过程中均不会执行。分享前检查用户或 Agent 自行写入文件的密钥。

消息与工具事件可携带 `turn_id`；消息 `id` 和事件 `seq` 用于增量去重。首次访问会把旧 state.json 复制进 SQLite journal，保留原文件不覆盖；后续历史与快照以 journal 为准。旧 state.json 不是新内容的备份，不应单独用于回滚。完整导出仍包含全部会话历史，不以界面的近期窗口为限。

## LaTeX

- GET `/{id}/latex`：首次初始化 `latex-workspace`，返回 `{main,engine,engines,compilation,version}`，不启动编译。可传 `if_version=`，完整已验证状态未变化时返回 HTTP 200 `{unchanged:true,version}`；任何引擎、编译、日志、错误或 PDF 可用性变化仍返回完整状态。服务端保持原有状态读取和校验，不缓存编译结果。
- POST `/{id}/latex/settings`：`{main,engine}`。main 相对 `latex-workspace`；固定引擎 `pdflatex/xelatex/lualatex`。
- POST `/{id}/latex/compile`：`{main?,engine?}`，立即返回后台状态；通过 GET latex 轮询。
- POST `/{id}/latex/cancel`：停止当前编译并保留源码。
- POST `/{id}/latex/forward-sync`：`{pdf,path,line,column}` → `{found,matches:[{page,x,y,width,height,page_width,page_height}],pdf}`。path 相对项目根，以 `latex-workspace/` 开头。
- POST `/{id}/latex/inverse-sync`：`{pdf,page,x,y}` → `{found,path,line,column,pdf}`。坐标均为 PDF 点、左上角原点，页码从 1 开始；必须绑定当前编译 PDF。陈旧 PDF/源码返回 409 `stale_pdf`/`stale_source`。
- POST `/{id}/latex/import-zip?replace=0|1`：原始 ZIP 字节 → `{imported,main,engine,compilation,engines}`。默认同名文件返回 409 `file_conflict`，确认后 `replace=1`；文件/目录类型冲突为 `type_conflict`。运行中项目拒绝导入，先完整验证再发布并支持失败回滚。
- `raw?path=` 支持单个字节 Range、206/416、HEAD 与 64 KiB 分块读取，供 PDF.js 按需加载；认证与主动内容附件限制不变。
- compilation 包含 `state:idle|running|done|error`、`log`、`errors:[{file,line,message}]`、成功时 `pdf` 与可选 `synctex`。pdf 为相对项目根的路径，通过 raw 接口读取。
- 编译是保存文件的快照；前端先处理脏缓冲/冲突。失败、中断或取消不把旧 PDF 标记成新结果。资源限额、包安装及信任边界见[用户指南](research-workspaces.md)。
