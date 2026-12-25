> 原件位置沿革：docs/A2A/ 为历史路径，调整副本与初建接口说明现同置于此，原协议见[契约登记](../../契约/README.md)。

# 安全经验知识智能体 A2A 接入开发指令

本文件是 [docs/A2A/A2A接入开发指令.md](../../README.md) 的调整副本。后续实现以本目录和 [大脑接入异构智能体接口标准 · A2A 1.0](../../契约/大脑与智能体交互协议/（旧）大脑接入异构智能体接口标准_A2A1.0稿.md) 为准。`docs/A2A/` 里的原文保留，不再作为服务端口径。

本仓库是 A2A 服务端（厂家智能体）。智慧大脑节点 6 是客户端。厂家只认本服务创建的 A2A `task.id`。

## 相对原文要抓住的服务端调整

| 项 | 本服务按 1.0 稿执行 |
| --- | --- |
| 传输 | 只实现 HTTP+JSON REST，请求头 `A2A-Version: 1.0`。路径相对 `supportedInterfaces[].url` |
| 默认入口 | 新建和点卡恢复都走 `POST /message:stream`。`POST /message:send` 必须实现，留给流式不可用时的降级 |
| 断流之后 | 已有 `task.id` 且不是点卡回传时，客户端只 `GET /tasks/{id}`。本服务把已推送的 Artifact 先落库。客户端断开不取消任务 |
| 同一任务上的澄清 | `TASK_STATE_INPUT_REQUIRED`，`data.status` 写 `need_clarify`。这条组合表示原任务还要续跑 |
| 改派 | `TASK_STATE_COMPLETED` 加 `data.status=need_delegate`。本服务不调用其他智能体 |
| 名片 | `supportedInterfaces`、`extendedAgentCard=false`、`securityRequirements.schemes`。响应用 `Cache-Control: no-store` |
| 幂等 | 同一个 `messageId` 不创建第二张任务，也不第二次执行。点卡用新 `messageId` 和原 `task.id` |
| 排除 | Push Notifications、`GET /tasks` 列表、Extended Agent Card、SubscribeToTask、Webhook、JSON-RPC、gRPC |

设计见 [A2A接入设计.md](A2A接入设计.md)。进度和代码差距见 [A2A接入执行文档.md](A2A接入执行文档.md)。

## 一、项目背景

当前项目基于 Python、FastAPI 和 LangGraph，已经完成安全经验知识库智能体的主体能力，包括：

- 细粒度意图分类；
- 三路径知识检索工作流；
- KingbaseES 知识叶子存储；
- Milvus 向量检索；
- 检索结果汇总与证据核对；
- 面向智能大脑的单步业务接口；
- 本地模拟对话页面。

本阶段在现有服务上增加 A2A Server，使智能大脑通过 A2A 1.0 HTTP+JSON 调用安全经验知识智能体。

## 二、技术依据

1. [大脑接入异构智能体接口标准 · A2A 1.0](../../契约/大脑与智能体交互协议/（旧）大脑接入异构智能体接口标准_A2A1.0稿.md)
2. [A2A接入设计.md](A2A接入设计.md)
3. [接口说明](初建智能体接口说明.md)
4. A2A Protocol Specification v1.0.0：<https://a2a-protocol.org/v1.0.0/specification/>

一期使用该规范的 HTTP+JSON REST 和 SSE。协议对象以同版本定义为准。场站业务字段只出现在 Message / Artifact 的 `data` 里。

线格式使用 `ROLE_*`、`TASK_STATE_*`，Part 用 `text` / `raw` / `url` / `data` 四选一，名片用 `supportedInterfaces`。资源路径是规范里的相对路径，不把 `/a2a/rest` 写成另一套前缀。`supportedInterfaces[].url`、部署基址和实际路由保持一致。

1.0 稿第 11 节里，本服务已经可以落地的决定：

- 只提供 HTTP+JSON，不另做 JSON-RPC 适配。
- `TASK_STATE_AUTH_REQUIRED` 本期不产生。
- Artifact 与 `TASK_STATE_INPUT_REQUIRED` 同时出现时，以任务状态为准。
- 流式过程中不回调大脑。
- `TASK_STATE_INPUT_REQUIRED` 后关闭当前 SSE。
- 拉名片公开；配置了令牌后，四个任务接口校验 Bearer。

租约计时、连续失败熔断、节点 7 验收和出站补查是否打开，由大脑负责。本服务保证断开后任务仍可查询。

## 三、开发原则

### 1. 现有业务复用

- 复用现有 FastAPI 服务和 LangGraph 知识问答工作流。
- 保留原有业务接口和模拟对话页面。
- 知识检索、证据核对和回答生成保持原调用方向。

### 2. A2A 协议接入

- A2A 通信放在独立适配层。
- 按 1.0 稿实现 Agent Card、Message、Task、Artifact 和五个接口。
- 一期必须提供 SSE。大脑新建任务和点卡恢复默认走 `POST /message:stream`。

### 3. 协议与业务解耦

- Message 的 `data` Part 接收 `lng.station.worker.input/v1`。
- Artifact 的 `data` Part 返回 `lng.station.worker.output/v1`。
- 入参、出参 Schema 以大脑注册表为准。名片不放 JSON Schema，也不使用名片 `extensions` 承载业务 Schema。
- 本仓库还没有独立的注册表文件。本期入参校验沿用现有 `StepInput`，出参沿用现有问答结果到工人输出的转换。

### 4. 任务编号与幂等

三个编号分开：

| 编号 | 谁使用 | 本服务 |
| --- | --- | --- |
| 信封 `task_id` | 平台和大脑，兼作主图检查点 | 不把它当作 `task.id` |
| `remote.handle` | 大脑检查点 | 保存本服务返回的 `task.id`。本服务没有这个字段 |
| A2A `task.id` | 双方 | 本服务生成。路径、`message.taskId`、SSE 里的 `taskId` 都用它 |

- 新建请求省略 `taskId`。服务端创建 `task.id` 和 `contextId`；客户端若在新建时带了 `contextId`，原样保存。
- 续跑只认 `message.taskId`。只带 `taskId` 时，从该任务读出 `contextId`。两者都带且不一致时返回 400，任务保持原样。
- `messageId` 按完整字符串唯一。重复提交返回原任务，不比较正文，不第二次执行。
- 点卡或澄清的下一句使用新 `messageId` 和原 `task.id`。`card_reply` 出现在请求里时返回 400。
- 1.0 稿建议的 `{信封 task_id}:{agent_id}:{本步序号}` 是调用方习惯。本服务不解析这段字符串。带 `attempt_id` 且每次都变化的值不能用来防双建；重试必须送回原来的 `messageId`。
- 第一帧发出前，`task.id` 与 `messageId` 的对应关系已经提交。调用方没收到第一帧而用同一 `messageId` 重试时，得到同一张任务。

### 5. 流式通信与查询

`POST /message:stream`：

- 请求头为 `Content-Type: application/json`、`Accept: text/event-stream`、`A2A-Version: 1.0`，以及鉴权头。
- HTTP 200，`Content-Type: text/event-stream`。每一帧只有 `task`、`statusUpdate`、`artifactUpdate` 之一。本服务不发送单独的 `message` 帧。
- 第一帧是带 `id` 和 `contextId` 的 `task`。状态可以是当时的实际状态，调用方不能假定一定是 `TASK_STATE_WORKING`。正常路径在调用问答前进入 `TASK_STATE_WORKING`，因此第一帧通常是这个状态。
- `statusUpdate` 和 `artifactUpdate` 都带 `taskId`、`contextId`。`status.message` 由本服务生成，包含 `messageId`、`contextId`、`taskId`、`role=ROLE_AGENT` 和 `parts`。
- 结构化结果放在 `artifactUpdate` 的 `data` Part。一期发送完整 Artifact，不使用 `append`、`lastChunk`。
- Artifact 先落库，再推 `artifactUpdate`。之后 `GET /tasks/{id}` 能读到这份 Artifact。
- `TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_REJECTED`、`TASK_STATE_CANCELED`、`TASK_STATE_INPUT_REQUIRED` 之后关闭这条流。
- 客户端断开或到达它自己的 `lease_seconds` 时，本服务继续执行，不把断开当成取消。本服务不读取 `lease_seconds`。
- 不实现 SubscribeToTask。1.0 稿没有选定它的 HTTP 方法，两条路径都不注册。

`POST /message:send` 与流式共用受理规则。`configuration.returnImmediately` 只作用于该接口：缺省和 `false` 等到终态或 `TASK_STATE_INPUT_REQUIRED`；显式 `true` 在进入 `TASK_STATE_WORKING` 后返回任务。流式忽略该字段。等待超过配置时返回 504，任务继续，不另建任务。

`GET /tasks/{id}` 返回同一任务的 `id`、`contextId`、`status` 和已落库的 `artifacts`。一期客户端用 `historyLength=0` 或不传该参数，响应不带 `history`。已有任务只能查询，不能借查询再建一张。

查询的 HTTP 结果按 1.0 稿第 7 节区分：200 返回任务；400 带第 5.1 节错误体；401 表示鉴权失败；404 表示任务不存在；5xx 表示服务端故障且任务号仍然有效。超时后任务是否已结束，以随后的 GET 为准。

### 6. 智能体职责边界

- 本智能体做安全经验知识的检索、证据核对和问答。
- 不回调大脑，不提供 Webhook，不调用即时通讯。
- 不调用其他场景智能体。范围外问题时，Artifact 写 `need_delegate`，`delegate_to` 取现有结果里的 `suggest_intent`。
- 不向 DCS、SIS、ESD 下发控制指令，也不在产物里要求绕过主图确认闸。
- 给人看的短句放在 `status.message` 和 `data.speech`。给节点 7 验收的结构放在 `data.output`。

### 7. 安全与可观测性

- 名片声明 Bearer。密钥放在 `Authorization` 头，不进入 JSON，不写入日志。
- 未配置令牌时，名片不写 `securitySchemes`。配置后，四个任务接口先鉴权再访问任务；拉名片保持公开。
- 日志记录 `agent_id`、`messageId`、`task.id`、`trace_id`、任务状态和错误原因。
- `actor.role`、`actor.org` 原样记录。它们不参与授权，本服务也不解释岗位枚举。

### 8. 状态

本服务写两层状态。A2A `status.state` 使用 `TASK_STATE_*`。业务态只写在 `Artifact.parts[].data.status`。

| 场景 | `status.state` | `data.status` |
| --- | --- | --- |
| 已提交或执行中 | `TASK_STATE_SUBMITTED` 或 `TASK_STATE_WORKING` | 不写完成态 |
| 还要在这张任务上补选、补一句或澄清 | `TASK_STATE_INPUT_REQUIRED` | `need_clarify` |
| 本步结束，建议换场景智能体 | `TASK_STATE_COMPLETED` | `need_delegate` |
| 本步结束，请验收 | `TASK_STATE_COMPLETED` | `completed` |
| 执行失败 | `TASK_STATE_FAILED` | `failed` |
| 拒绝执行 | `TASK_STATE_REJECTED` | 可不写。知识问答失败不使用这个状态 |
| 任务取消 | `TASK_STATE_CANCELED` | 可不写 |
| 需要任务内授权 | `TASK_STATE_AUTH_REQUIRED` | 可不写。本期不产生 |

`TASK_STATE_INPUT_REQUIRED` 的产物禁止把 `data.status` 写成 `completed`。`need_clarify` 配上 `TASK_STATE_COMPLETED` 表示原任务不再续跑；本智能体的澄清不使用这组组合。

`data.status=completed` 时，`output` 必须是对象，并满足本期出参契约。缺失或无法校验时，任务改为 `TASK_STATE_FAILED`，`output.error` 为 `worker_failed`。本服务写出的 Artifact 总是带明确的 `data.status`。

`options` 为 `[{"id","label"}]`。选项只从同时具备 `id` 和 `label` 的结构转换。

大脑把 `TASK_STATE_INPUT_REQUIRED` 译成确认卡或澄清卡，把 `need_delegate` 交回节点 3。这是调用方行为。本服务不实现 `pending_node`、`gate` 和 `option_id` 卡片协议。

### 9. 取消

`POST /tasks/{id}:cancel` 由大脑终止闸调用。请求体可以是空对象 `{}`，只影响路径中的任务。

- 成功时返回更新后的 Task，状态为 `TASK_STATE_CANCELED`。
- 对已经取消的任务再次取消，返回 HTTP 200 和原任务。
- 已完成、失败或拒绝时返回 HTTP 400，`reason` 为 `TASK_NOT_CANCELABLE`。
- 任务不存在返回 HTTP 404，`reason` 为 `TASK_NOT_FOUND`。
- 正在执行的同步问答不能从调用内部打断。取消先落状态；这次调用若随后返回，结果丢弃，不得改回完成态。取消前已经落库的 Artifact 保留。

### 10. 素材

`step_input` 里的问句是本期知识问答的业务入参。Part 若带 `raw`，按 base64 解码后不超过 2 MiB。`url` 只保存，本期不下载。`card_reply`、信封 `task_id` 不进入问答。

## 四、一期接口

路径相对于已发布的 `supportedInterfaces[].url`：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/.well-known/agent-card.json` | 返回 Agent Card |
| `POST` | `/message:stream` | 流式创建任务，或在 `TASK_STATE_INPUT_REQUIRED` 上继续 |
| `POST` | `/message:send` | 同一套受理规则的 JSON 响应 |
| `GET` | `/tasks/{id}` | 查询任务和已落库 Artifact |
| `POST` | `/tasks/{id}:cancel` | 取消该任务 |

`POST /message:stream` 和 `POST /message:send` 要求 `Content-Type: application/json`。四个任务接口要求 `A2A-Version: 1.0`。`GET /tasks/{id}` 没有请求体。取消可以空体或 `{}`。版本不符返回 400 `VersionNotSupportedError`。内容类型不符返回 400 `ContentTypeNotSupportedError`。错误体含 `error.code`、`error.status`、`error.message`；A2A 错误的 `details` 使用 `google.rpc.ErrorInfo`，`domain` 为 `a2a-protocol.org`。

一期不实现：

- Push Notifications；
- `GET /tasks` 任务列表；
- Extended Agent Card；
- SubscribeToTask（`POST /tasks/{id}:subscribe` 与 proto 里的 GET 都不实现）；
- Webhook、JSON-RPC、gRPC；
- 服务端主动调用大脑或其他场景智能体。

`GET /health` 仍只给本进程运维使用。A2A 能否派发新任务，以名片是否合法且 `capabilities.streaming=true` 为准。

## 五、开发阶段

架构差异、业务适配、内存状态机和五个接口已经有结果，见执行文档。路由默认调用现有知识问答。剩余工作：

1. Agent Card、Message、Task、Artifact 和错误体已经落地。
2. 五个接口和 SSE 已挂载。任务与 Artifact 的提交先于对应帧。
3. 假执行已换成适配层。范围外仍写成 `need_delegate`，澄清仍停在 `TASK_STATE_INPUT_REQUIRED`。
4. SQLite 已在进程启动时打开并回收中断任务，协议路由使用同一存储。同一个 `messageId` 不双开。澄清状态和产物随存储一起提交，随后可以用新 `messageId` 继续。
5. 独立 A2A Client 已按第六节验收。现有 `/v1` 接口和 `/brain` 页面保持可用。

## 六、验收要求

服务端要能演示：

- 名片 HTTP 200，含 `name`、`description`、`version`、`skills`，`supportedInterfaces` 中有 `protocolBinding=HTTP+JSON` 和 `protocolVersion=1.0`，没有顶层 `url` 和顶层 `protocolVersion`。
- `capabilities.streaming=true`，`pushNotifications=false`，`extendedAgentCard=false`。响应头 `Cache-Control: no-store`。
- 启用 Bearer 时，名片含 `securitySchemes.bearer.httpAuthSecurityScheme` 和带 `schemes` 的 `securityRequirements`。
- 新建流的第一帧是带 `id`、`contextId` 的 `task`。没有 message-only 流。
- 推送过的完整 Artifact 在断开后仍能由 `GET /tasks/{id}` 读到。断开期间任务继续；GET 能看到 `TASK_STATE_WORKING` 或终态。
- 同一个 `messageId` 不创建第二张任务。澄清续跑使用原 `task.id` 和新 `messageId`。
- 澄清时任务为 `TASK_STATE_INPUT_REQUIRED`，`data.status` 为 `need_clarify`，当前流结束。有选项时 `options[].id` 可对账。
- 范围外为 `TASK_STATE_COMPLETED` 且 `data.status` 为 `need_delegate`。
- 取消成功时返回更新后的 Task。
- HTTP 错误符合第四节的错误体。401 不泄露任务是否存在。
- 日志有 `agent_id`、`messageId`、`task.id`、`trace_id`、状态和错误原因，没有密钥。

## 七、执行要求

实现时先读现有 `app/a2a/adapter.py`、`app/a2a/machine.py` 和本目录三份文档。知识检索逻辑保持原样。

适配层的 `task_outcome`、内存状态机和 SQLite 存储已经使用 `TASK_STATE_*`。`need_clarify` 在同一次迁移进入 `TASK_STATE_INPUT_REQUIRED` 并保存产物。路由层不要把完成态临时改名。五个接口已挂载，默认调用 `adapt_worker`。进程启动会回收中断任务。独立客户端在 `app/a2a/client.py`，验收见 `tests/test_a2a_client.py`。计划内的服务端节点已经做完。

每个工作节点记录修改文件、目的、接口变化和测试结果。
