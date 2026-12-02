# 安全经验知识智能体 A2A 接入开发指令

本文件整理自 ChatGPT 对话「文件分类建议」（conversation id：`6b07a386-93e8-83e8-9deb-ad78e14b35df`）中的开发指令，作为本仓库后续实现的工作口径。具体字段以仓库内的项目契约、A2A 讨论稿和正式规范复核结果为准。现行实现以 `docs/A2A_1.0` 为准：本智能体的 `need_clarify` 进入 `TASK_STATE_INPUT_REQUIRED`。

## 一、项目背景

当前项目基于 Python、FastAPI 和 LangGraph，已经完成安全经验知识库智能体的主体能力，包括：

- 细粒度意图分类；
- 三路径知识检索工作流；
- KingbaseES 知识叶子存储；
- Milvus 向量检索；
- 检索结果汇总与证据核对；
- 面向智能大脑的单步业务接口；
- 本地模拟对话页面。

本阶段在现有服务上增加 A2A Server 能力，使智能大脑能够通过 A2A 协议调用安全经验知识智能体。

## 二、技术依据

开发时同时参考以下资料：

1. `00输入/A2A/大脑接入异构智能体接口标准_A2A初稿.md`
2. `00输入/场站智能大脑异构智能体接入方案.md`
3. `docs/接口说明.md`
4. `00输入/安全经验知识库智能体设计.md`
5. `00输入/LangGraph主图设计.md`
6. A2A Protocol Specification v1.0.0：<https://a2a-protocol.org/v1.0.0/specification/>

项目一期使用 A2A 1.0.0 的 HTTP+JSON REST 绑定，并支持 SSE 流式通信。当前阶段不实现 JSON-RPC 或 gRPC，也不引入与 1.0.0 线格式冲突的自定义协议字段。

2026-11-27 裁定：线上 JSON 以 A2A Specification 1.0.0 为准。场站初稿示例中的 `kind`、名片顶层 `url`、顶层 `protocolVersion`、短名 `role` 和短名 `state` 不再作为本服务的合法线格式。业务规则、五个接口、幂等、断流后续跑和排除项仍按本指令与初稿执行。对照表见 [A2A接入设计.md](A2A接入设计.md)。

REST 资源路径相对于 `supportedInterfaces[0].url` 解析。实现时使用标准定义的资源路径，不把场站示例中的 `/a2a/rest` 写死为另一套协议前缀。该 `url`、服务部署基址和实际路由必须一致。

## 三、开发原则

### 1. 现有业务复用
- 复用现有 FastAPI 服务和 LangGraph 知识问答工作流。
- 保留原有业务接口和模拟对话页面。
- 不重写已经完成的知识检索、证据核对和回答生成逻辑。

### 2. A2A 协议接入
- 增加独立的 A2A Server 通信适配层。
- 严格按照项目《大脑接入异构智能体接口标准_A2A初稿》实现 A2A 1.0 HTTP+JSON REST。
- 一期必须支持 SSE 流式通信。
- 实现 Agent Card、Message、Task、Artifact 等协议对象。
- 实现项目规定的五个 A2A 接口。

### 3. 协议与业务解耦
- 严格分离 A2A 协议数据和 LNG 项目业务契约。
- 使用 Message 的 data Part 接收业务输入。
- 使用 Artifact 的 data Part 返回结构化业务结果。
- 入参、出参 Schema 以大脑注册表中的最终契约为准，不将业务 Schema 自行扩展进 Agent Card。

### 4. 任务管理与幂等
- 严格区分 A2A Task ID 与大脑信封 task_id。
- A2A Task ID 由本服务创建和管理。
- 持久化 Task 状态、Message 关联信息和 Artifact。
- 同一逻辑请求的重复提交必须复用相同 messageId，防止重复创建任务。
- 用户补充信息恢复原任务时，复用原 taskId，使用新的 messageId。

### 5. 流式通信与任务恢复
- SSE 断开不代表后台任务取消，后台任务应继续执行。
- 第一帧必须返回包含 task.id 的 Task。
- 按 A2A 标准发送 statusUpdate、artifactUpdate 和终态。
- Artifact 必须在推送前持久化。
- 支持通过 GET /tasks/{id} 查询任务状态和完整结果。
- 正确实现任务取消，避免取消请求误终止其他任务。

### 6. 智能体职责边界
- 本智能体只负责安全经验知识域的检索、证据核对和问答。
- 不主动回调智能大脑，不实现 Webhook。
- 不直接调用其他场景智能体。
- 需要其他场景能力时，通过 Artifact 返回 need_delegate，由智能大脑节点3重新派发。
- 不绕过智能大脑的人工确认闸和场站控制权限约束。

### 7. 安全与可观测性
- 按 Agent Card 声明鉴权方案，通过 HTTP Header 传递密钥。
- 不在日志、JSON 业务载荷中暴露密钥。
- 记录 agent_id、messageId、task.id、trace_id、任务状态及错误信息。
- 对接口参数、任务状态和 Artifact 进行严格校验。

### 8. 开发与测试
- 保留原有业务接口，使用独立 A2A Client 模拟智能大脑。
- 逐个验证五个 A2A 接口。
- 验证重复请求、断流恢复、任务查询、取消、业务结果验收等场景。
- 正式联调前，对照项目标准和 A2A 1.0 官方规范进行协议一致性检查。

### 9. 协议边界与编号规则

服务端必须区分以下三个编号：

| 编号 | 用途 | 处理规则 |
| --- | --- | --- |
| 大脑信封 `task_id` | 平台和大脑的一场场站任务 | 不作为 A2A Task ID 发送给本服务 |
| 大脑内部 `remote.handle` | 大脑检查点保存的远程句柄 | 保存本服务返回的 A2A `task.id` |
| A2A `task.id` | 本服务创建并管理的任务 | 路径、`message.taskId` 和 SSE 事件中的 `taskId` 统一使用此编号 |

本服务创建的 A2A Task ID 必须独立于大脑信封 `task_id`。已有任务只能通过原有 A2A `task.id` 查询、恢复或取消。

### 10. Agent Card 要求

`GET /.well-known/agent-card.json` 必须返回可校验的 Agent Card，至少包含 `name`、`description`、`version`、`supportedInterfaces`、`capabilities`、`defaultInputModes`、`defaultOutputModes` 和 `skills`。`supportedInterfaces[0]` 包含 `url`、`protocolBinding=HTTP+JSON` 和 `protocolVersion=1.0`。每个 skill 包含 `id`、`name`、`description` 和 `tags`。一期 `capabilities.streaming` 必须为 `true`，`pushNotifications` 为 `false`。启用鉴权时声明 `securitySchemes.bearer.httpAuthSecurityScheme` 和 `securityRequirements`。

Agent Card 不承载业务输入或输出 JSON Schema。业务 Schema 由大脑注册表按 `agent_id` 和技能定义，服务端按该契约校验 Message.data 和 Artifact.data。拉取 Agent Card 时使用 `Cache-Control: no-store`，不能用过期的成功响应判断服务仍然可用。

大脑以 Agent Card 的合法性和 `capabilities.streaming` 判断是否可派发新任务，不另开 `/health` 作为 A2A 可用性依据。缺少 `name`、`skills` 或流式能力，返回 4xx、5xx 或超时，都应被标记为未就绪。连续任务级失败后的熔断、重新拉卡片和注册表标记属于大脑适配器职责。

### 11. Message、Task 和 Artifact 规则

大脑发送的 Message 使用 `role=ROLE_USER`，必须包含 `messageId`，以及至少一个内容字段为 `data`、`mediaType=application/json` 的 Part。新建时 `taskId` 为空；续跑时携带原 A2A `taskId`。`contextId` 与 `taskId` 同时出现时必须匹配，不匹配则拒绝。业务数据至少包含 `schema`、`trace_id`、`actor`、`contract` 和 `step_input`。`step_input` 的字段、类型和含义以注册表业务 Schema 为准，由适配层校验，不写入 Agent Card。

同一逻辑步骤的重发必须复用同一个 `messageId`。用户补充信息恢复原任务时复用原 A2A `taskId`，同时使用新的 `messageId`。`card_reply` 只存在平台和大脑之间，不能原样发送给本服务，也不能把用户原文重新送回大脑意图识别节点。

服务端返回的结构化业务结果放在 Artifact 的 `data` 内容中，媒体类型为 `application/json`。工人输出至少包含 `schema`、`status`、`output`、`progress`、`speech`、`options` 和 `delegate_to`。`output` 必须能通过注册表出参 Schema 校验。服务端发出的 `status.message` 必须带自己的 `messageId`。

`options` 使用 `[{"id":"...","label":"..."}]`。需要用户选择时使用结构化选项，不能让大脑从散文中猜选项 ID。`status` 业务态只写在 Artifact.data 中，不能与 A2A Task 生命周期状态混写。

业务状态和 A2A Task 状态必须分开处理：

| A2A Task 状态 | Artifact 业务状态 | 工人出口 |
| --- | --- | --- |
| `TASK_STATE_WORKING` 或其他非终态 | 执行中 | `running` |
| `TASK_STATE_INPUT_REQUIRED` | 等待用户输入 | `waiting_hitl` |
| `TASK_STATE_COMPLETED` | `completed` | `completed` |
| `TASK_STATE_COMPLETED` | `need_clarify` | `need_clarify` |
| `TASK_STATE_COMPLETED` | `need_delegate` | `need_delegate` |
| `TASK_STATE_FAILED`、`TASK_STATE_REJECTED` 或 `TASK_STATE_CANCELED` | `failed` 或空 | `failed` |

`need_clarify` 和 `need_delegate` 不能被大脑当作成功回答。需要其他场景智能体时返回 `need_delegate`，由大脑重新派发。

Task 为 `TASK_STATE_INPUT_REQUIRED` 时，Artifact 不能同时标记为 `completed`。Task 为 `TASK_STATE_COMPLETED` 时，大脑再按 Artifact 业务状态决定验收、澄清或改派。

### 12. 流式和非流式行为

`POST /message:stream` 是新建和点卡恢复的默认入口，必须返回 SSE。请求使用 `Content-Type: application/json`、`Accept: text/event-stream`、`A2A-Version: 1.0` 和鉴权头。第一帧必须是同时带有 `task.id` 和 `contextId` 的 `task` 事件，不能以无任务号的 `message` 事件开局。

每个 SSE `data:` 事件只能包含 `task`、`message`、`statusUpdate` 或 `artifactUpdate` 中的一个字段。`statusUpdate` 和 `artifactUpdate` 都带 `taskId` 与 `contextId`。面向现场的短文本放在 `status.message`，该 Message 含 `messageId`。结构化结果只能放在 `artifactUpdate` 的 `data` 内容中。Artifact 必须在发送 `artifactUpdate` 前持久化，之后 `GET /tasks/{id}` 返回的最后一份 Artifact 必须与最后一帧一致。任务进入 `TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_REJECTED` 或 `TASK_STATE_CANCELED` 后关闭流。

`TASK_STATE_INPUT_REQUIRED` 可以推送状态后关闭流。大脑看到该状态后负责处理确认卡。SSE 断开或达到注册表 `lease_seconds` 时，后台任务继续执行，不能因为连接断开而取消任务。同一 `messageId` 可以再次打开 `message:stream` 接收当前快照和后续事件。没有原 `messageId` 时通过 `GET /tasks/{id}` 查询同一任务，不能重新创建任务。一期不实现 `POST /tasks/{id}:subscribe`。

`POST /message:send` 必须实现，用于非流式调用和流式能力不可用时的降级。只有流式建立返回 HTTP `405` 或规范定义的 `UnsupportedOperationError` 时才降级到该接口。降级请求显式发送 `configuration.returnImmediately=true`，随后查询同一 Task。缺省或 `false` 时服务端等待终态或中断态，不把缺省改成非阻塞。

`GET /tasks/{id}` 返回同一 Task 的 `id`、`contextId`、`status` 和 `artifacts`，可选 `historyLength=0` 以不读取聊天历史。已有任务句柄只能查询，不能再次创建。`POST /tasks/{id}:cancel` 允许空对象请求，并且只能影响路径中的任务。重复取消已取消任务视为成功。取消已完成、失败或拒绝的任务返回 HTTP 400，对应 `TaskNotCancelableError`。

Message.data 中的素材 URL 必须能被办公网服务访问，并由大脑或能力平台提供短时有效地址。无法访问时按注册表契约使用 `raw` Part，单 Part 体积遵守该智能体契约的上限，建议不超过 2 MiB。

当 `GET /tasks/{id}` 返回 400 或超时时，调用方保持 `running`，不创建新任务。任务不存在时返回失败语义。

## 四、一期接口

必须实现以下接口：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/.well-known/agent-card.json` | 返回 Agent Card |
| `POST` | `/message:stream` | 流式创建或恢复任务 |
| `POST` | `/message:send` | 非流式创建或恢复任务 |
| `GET` | `/tasks/{id}` | 查询任务和 Artifact |
| `POST` | `/tasks/{id}:cancel` | 取消任务 |

其中 `/message:stream` 是智能大脑默认的调用方式。A2A 请求必须携带 `A2A-Version: 1.0`，鉴权信息放在 HTTP 头中，密钥不写入 JSON 请求体。

一期不实现 Push Notifications、`GET /tasks` 任务列表、Extended Agent Card、`POST /tasks/{id}:subscribe` 任务重新订阅、Webhook 回调、JSON-RPC 或 gRPC。服务端不主动调用智能大脑，也不直接调用其他场景智能体。对方不得要求绕过主图确认闸向 DCS、SIS 或 ESD 下发控制指令。

## 五、开发阶段

1. 分析现有项目代码和接口契约，形成差异分析。
2. 设计 A2A Server 模块结构、数据模型和任务持久化方案。
3. 实现 Agent Card、Message、Task 和 Artifact 数据模型。
4. 实现五个接口和 SSE 事件流。
5. 对接现有 LangGraph 工作流，完成业务入参与出参转换。
6. 实现任务状态管理、幂等去重、断流恢复和取消机制。
7. 使用模拟 A2A Client 完成端到端测试。

## 六、验收要求

需要验证以下行为：

- Agent Card 能够正确读取；
- 智能大脑能够下发知识问答任务；
- 调用能够立即得到 A2A Task ID；
- SSE 能够返回任务状态更新；
- Artifact 能够返回结构化知识问答结果；
- 任务完成后能够查询完整结果；
- 重复 `messageId` 不会重复执行任务；
- SSE 断开后任务仍能继续执行；
- 任务能够正确取消；
- 业务 Schema 和 A2A 协议结构通过校验。
- Agent Card 包含 `supportedInterfaces`、带 `description` 的技能、流式能力和鉴权声明，并使用 `Cache-Control: no-store`；
- SSE 第一帧是带 `task.id` 和 `contextId` 的 `task`，后续 `statusUpdate` 与 `artifactUpdate` 也带 `contextId`，不存在 message-only 流；
- 同一 `messageId` 不会重复创建任务，恢复任务使用原 `taskId` 和新的 `messageId`；`contextId` 与 `taskId` 不一致时拒绝；
- `TASK_STATE_INPUT_REQUIRED`、`need_clarify` 和 `need_delegate` 按状态映射验收；
- 办公网可访问输入素材 URL，无法访问时按契约使用 `raw` Part；
- 日志记录 `agent_id`、`messageId`、A2A `task.id`、`trace_id`、任务状态和错误信息，不记录密钥或 API Key；
- HTTP 401、403、400、405、超时和任务不存在等错误符合标准处理。

Artifact 在发送 `artifactUpdate` 前必须持久化。大脑断开 SSE 后，通过 `GET /tasks/{id}` 读取同一任务和最后一份完整 Artifact。项目一期不使用 Push Notifications，智能体不向大脑发起回调。

## 七、执行要求

先阅读现有项目代码和指定文档，再修改代码。实施顺序采用 Agent Card、Message、Task、Artifact、SSE、任务持久化和端到端验收的模块顺序。

正式实现前先提交现有架构分析、A2A 接入差异表、目录结构调整建议、分阶段开发计划、风险与待确认事项。方案确认后再按模块实施。本次执行文档用于记录这一审查节点和后续确认结果。

每个工作节点都要记录修改文件、修改目的、接口变化和测试结果。不得为了增加 A2A 而重写已经完成的知识检索业务逻辑。

