# A2A 接入执行文档

## 文档用途

本文件记录安全经验知识智能体接入 A2A Server 的执行状态、工作节点、验证证据、风险和后续动作。每完成一个实质工作节点就更新一次。下文早期节点仍保留当时的记录。现行澄清映射以 `docs/A2A_1.0` 为准：`need_clarify` 进入 `TASK_STATE_INPUT_REQUIRED`。

执行依据见 [A2A接入开发指令.md](A2A接入开发指令.md)。

## 当前状态

更新时间：2026-11-27

当前工作节点：第六节点，任务状态机

整体状态：业务适配和任务状态机已完成。状态名仍是语义名。持久化、协议模型和五个接口尚未实现

| 节点 | 内容 | 状态 |
| --- | --- | --- |
| 1 | 现有架构、接口契约和 A2A 差异分析 | 已完成 |
| 2 | A2A 模块结构、协议模型和任务存储设计 | 已修订，待复核 |
| 3 | Agent Card、Message、Task、Artifact 模型 | 待执行 |
| 4 | 五个接口和 SSE 事件流 | 待执行 |
| 5 | A2A 业务适配层和 LangGraph 工作流对接 | 已完成 |
| 6 | 持久化、幂等、断流恢复和取消 | 进行中，状态机已完成 |
| 7 | 模拟 A2A Client 端到端验收 | 待执行 |

## 第一节点 现有架构与差异分析

### 1. 已有服务入口

`app/main.py` 提供以下现有能力：

- `GET /health` 和 `GET /ready`；
- `GET /v1/kb/leaves/{leaf_id}`；
- `POST /v1/knowledge/search`；
- `POST /v1/knowledge/query`；
- `POST /v1/agent/safety_experience_kb/invoke`；
- `POST /v1/kb/ingest`；
- Milvus 只读查看接口；
- `/brain` 模拟页面。

现有业务入口可以作为 A2A 适配层的内部执行能力。`/v1/agent/safety_experience_kb/invoke` 的调用契约已经包含 `task_id`、`request_id`、`trace_id`、`actor` 和 `step_input`，其回答结果也已经具备 `status`、`speech`、`output`、`progress`、`cards` 和 `remote` 字段。

### 2. 现有工作流边界

`app/agent_invoke.py` 负责一次业务步骤的入参与出参转换，并调用 `app.query.answer_question`。该模块没有任务快照、任务状态、后台任务、SSE 或取消处理。

`app/agent_graph.py` 是单次问答图，包含分类、本体路径、关键词路径、向量路径和结果汇总。代码明确使用无检查点、无中断的一次性执行方式。

因此，A2A 任务层应放在现有问答逻辑外部。现有问答函数继续负责业务结果，A2A 层负责协议解析、任务生命周期、持久化、幂等、流式事件和恢复。

### 3. 与 A2A 一期要求的差异

| 能力 | 当前状态 | A2A 一期要求 | 差异处理 |
| --- | --- | --- | --- |
| Agent Card | 未实现 | `GET /.well-known/agent-card.json` | 新增 Agent Card 路由和固定能力声明 |
| 流式下发 | 未实现 | `POST /message:stream`，SSE | 新增流式任务服务和事件序列 |
| 非流式下发 | 未实现 | `POST /message:send` | 新增同步任务入口，复用同一任务服务 |
| 任务查询 | 未实现 | `GET /tasks/{id}` | 新增持久化任务查询 |
| 任务取消 | 未实现 | `POST /tasks/{id}:cancel` | 新增取消状态和执行协作 |
| Task | 当前只有业务信封中的 `task_id` | A2A `task.id` 必须独立 | 新建 A2A Task ID，禁止复用大脑信封号 |
| Message | 当前没有 A2A `messageId` | 重发必须按 `messageId` 去重 | 新增消息索引和重复请求返回规则 |
| Artifact | 当前结果位于业务 `output` | 结构化结果必须放 Artifact.data | 增加业务输出到 Artifact 的转换 |
| 持久化 | 当前一次调用不保存检查点 | 任务和 Artifact 必须可查询、可恢复 | 设计独立任务存储 |
| SSE 断开 | 当前没有 SSE | 断流不能取消后台任务 | 将任务执行和 SSE 响应解耦 |
| 鉴权 | 当前接口说明写明无鉴权 | A2A 约定使用 HTTP 头鉴权 | 需要在实现节点确认开发环境和部署环境策略 |

### 4. 可直接复用的代码

- `app.query.answer_question` 作为知识问答执行入口。
- `app.agent_invoke.AgentInvokeRequest` 作为业务载荷转换参考。
- `app.agent_invoke.invoke_agent` 作为 A2A `data` Part 到业务入参的适配参考。
- `app.agent_graph.get_agent_graph` 作为单次知识问答工作流入口。
- 现有 `output.citations`、`speech` 和 `status` 作为 Artifact.data 的来源字段。

### 5. 需要在后续节点确认的事项

1. Agent Card 的部署基址和 `url` 需要确定。接口资源路径固定相对于 Agent Card 的 `url` 解析，不再把 `/a2a/rest` 当成另一套路径规则。
2. 任务存储使用本地 SQLite、KingbaseES 业务表，还是部署环境提供的独立存储。实现必须满足进程重启后可查询和恢复。
3. 需要确定开发环境和生产环境的 Bearer 鉴权配置、`securitySchemes` 内容、密钥来源和轮换方式。A2A 请求仍必须把密钥放在 HTTP Header，不能放入 JSON。
4. 业务输入和输出 Schema 由大脑注册表按 `agent_id` 和技能定义。下一节点需要把当前 `output` 映射到 `Artifact.data`，并落实 `need_clarify`、`need_delegate` 等状态。
5. 取消任务时，需要让后台执行及时停止，并保证已持久化的 Artifact 和终态一致。

以上五项已由 2026-11-27 的设计修订收口，以 [A2A接入设计.md](A2A接入设计.md) 为准。其中同步问答不能从调用内部打断，取消后的结果丢弃规则写在设计第 7 节。

## 输入文档一致性复核

本次复核对象包括 A2A 接口标准初稿、场站智能大脑异构智能体接入方案、现有接口说明、智能体设计文档、LangGraph 主图设计、引用对话中的开发指令和本目录下的两个 A2A 文档。

| 输入要求 | 开发指令覆盖 | 执行文档记录 | 当前代码状态 |
| --- | --- | --- | --- |
| A2A 1.0 HTTP+JSON REST，必选 SSE，不实现 JSON-RPC 和 gRPC | 已覆盖 | 已记录为一期范围 | 尚未实现 A2A Server |
| 五个固定接口 | 已覆盖 | 差异表已列出 | 五个接口均未实现 |
| Agent Card 字段、`streaming=true`、skills、鉴权声明和禁用缓存 | 已覆盖 | 列为协议模型设计要求 | 尚未实现 |
| Agent Card 负责可用性判断，不另开 `/health`，连续任务失败后的熔断由大脑适配器承担 | 已覆盖 | 已标记为调用方边界 | 本服务尚未实现 Agent Card |
| 三层编号和 A2A `task.id` 独立性 | 已覆盖 | 差异表和后续设计要求已记录 | 现有业务接口仍使用信封 `task_id` |
| Message `data` Part、`mediaType`、注册表 Schema 和 `messageId` 幂等 | 已覆盖 | 列入模型与存储设计入口 | 现有接口没有 A2A `messageId` |
| Artifact `data`、持久化先于推帧、查询结果一致 | 已覆盖 | 列入验收主线 | 现有服务没有 Artifact 持久化 |
| SSE 第一帧 Task、单事件字段、终态关闭和断流续跑 | 已覆盖 | 列入接口和测试节点 | 现有服务没有 SSE |
| `message:send` 只作为流式 405 或 UnsupportedOperationError 的降级 | 已覆盖 | 列入接口设计要求 | 尚未实现 |
| Task 状态与业务状态分离 | 已覆盖 | 列入状态映射设计 | 现有工人契约尚未承载 A2A 状态 |
| Artifact `options` 使用 `id`/`label`，`input-required` 不标业务 `completed` | 已覆盖 | 列入状态映射设计 | 尚未实现 |
| `input-required`、`need_clarify`、`need_delegate` 和取消 | 已覆盖 | 列入后续节点 | 尚未实现 |
| 素材 URL 可达，失败时使用契约约定的 `raw` Part | 已覆盖 | 列入 Message 校验设计 | 尚未实现 |
| 不回调大脑、不直接调用其他场景智能体、不绕过控制确认闸 | 已覆盖 | 列入执行边界 | 当前服务无 A2A 调用能力 |
| 排除 Push Notifications、任务列表、Extended Card、Subscribe、Webhook | 已覆盖 | 列入一期排除项 | 尚未实现 |

复核结论是两个新增文档现已覆盖输入文档中与本 A2A Server 实现直接相关的要求。需要大脑主图承担的注册表、检查点、节点 7 验收、scheduler tick 和熔断行为已标注为调用方边界，后续不能误写入本服务。

## 第一节点验证记录

本节点完成了以下检查：

- 检查 `app/main.py`、`app/agent_invoke.py`、`app/agent_graph.py` 和现有测试入口。
- 检查 `docs/接口说明.md`、`PLAN.MD`、A2A 接口标准初稿、场站接入方案和智能体设计文档。
- 检查仓库文件清单，确认当前没有 A2A Server 路由、任务存储模块或 SSE 实现。
- 检查 Git 工作区，发现已有未提交修改。本节点没有修改这些已有文件。
- 运行 `.\\.venv\\Scripts\\python.exe -m unittest discover -s tests -q`，共 70 项，68 项通过。剩余 2 项依赖 KingbaseES 容器，当前 Docker Linux 引擎未连接，未归因于本节点新增文档。
- 运行不依赖 KingbaseES 的现有测试组，共 41 项，全部通过：`test_agent_invoke`、`test_conclude`、`test_agent_graph`、`test_brain_page`、`test_ontology` 和 `test_keyword_modes`。
- 对开发指令和执行文档逐项检索 A2A 版本、五个接口、Agent Card、三层编号、Message/Artifact、SSE、状态映射、降级、排除项和方案交付物，必需标记全部存在。
- 检查 Markdown 标题层级和 `git diff --check`，没有发现格式错误。

本节点新增或修改的文件只有本执行文档和 [A2A接入开发指令.md](A2A接入开发指令.md)。

### 节点交付记录

- 修改文件：`docs/A2A接入开发指令.md`、`docs/A2A接入执行文档.md`。
- 修改目的：保存引用对话的开发口径，补齐输入文档要求，并记录第一节点的架构、差异分析和一致性复核。
- 接口变化：没有修改运行代码，没有新增或改变 HTTP 接口。
- 测试结果：文档内容和链接已检查，`git diff --check` 通过，现有基础测试 41 项通过，完整测试的 2 个 KingbaseES 依赖项因 Docker 引擎未连接而未通过。

## 第二节点 A2A 模块、协议模型和任务存储设计

设计全文见 [A2A接入设计.md](A2A接入设计.md)。本节点没有改业务代码，也没有新增 `app/a2a/` 或 A2A 单测。

2026-11-27 吸收设计审查后，线格式改为 A2A 1.0.0 HTTP+JSON。模块划分、SQLite 和“A2A 层包在现有问答外面”保持不变。审查里的阻塞项按下面收口：

| 审查项 | 修订 |
| --- | --- |
| 协议版本口径 | 只使用 1.0.0 线格式。Part 靠内容字段区分，名片使用 `supportedInterfaces`，枚举使用 `ROLE_*` 和 `TASK_STATE_*`。初稿里的 `kind` 和顶层 `url` 不再作为合法格式 |
| `returnImmediately` | 缺省和 `false` 等待终态或中断态。只有显式 `true` 立即返回。超时返回 HTTP 504，任务继续 |
| `contextId` | 新建时可以保存客户端提供的值。与 `taskId` 不一致时返回 400，不静默忽略，也不另生成上下文 |
| SSE 事件 | `statusUpdate` 和 `artifactUpdate` 都带 `contextId`。`status.message` 由服务端生成并带 `messageId` |
| 取消与重启 | 取消立即把可取消任务写成 `TASK_STATE_CANCELED`，进行中的同步问答结果丢弃。重启同时回收 `SUBMITTED` 和 `WORKING`，并先写入可查询的失败 Artifact |
| 终态取消的 HTTP | 已完成、失败、拒绝返回 400 `TASK_NOT_CANCELABLE`。重复取消已取消任务仍返回 200 |
| 名片 skill | `skills[].description` 必填 |
| 访问范围 | 单一 Bearer 信任域。先鉴权再查任务，`actor` 不作为 ACL |
| 工作中重连 | 同一 `messageId` 再次 `message:stream` 时发送快照并转发后续事件。一期仍不实现 `:subscribe` |
| 错误体 | `google.rpc.Status`，`error.code` 为 HTTP 数字，`details` 含 `ErrorInfo` |
| Schema 边界 | 注册表字段由适配层按现有 `StepInput` 校验。协议模型不收录业务字段，名片不放 JSON Schema |

注册表的保管、大脑检查点、`remote.handle`、节点 7 验收、scheduler tick、连续失败熔断和租约计时仍由大脑承担。

## 第二节点验证记录

- 对照 A2A Specification 1.0.0 的 Part、Agent Card、`SendMessageConfiguration`、多轮 `contextId`、流事件、错误映射和授权范围，修订设计中的对应条款。
- 对照场站初稿，保留五个接口、工人载荷、幂等、断流后再查和一期排除项，并在设计第 1 节列出初稿示例与 1.0.0 线格式的字段对照。
- 同步 [A2A接入开发指令.md](A2A接入开发指令.md) 里仍要求 `kind`、顶层 `url` 和缺省非阻塞的句子，避免两份口径再分叉。
- 检查仓库中不存在 `app/a2a/`。本轮没有改业务代码，也没有新增测试。
- 检查三份文档的标题层级，并检查本次 Markdown 的行尾空白。

### 节点交付记录

- 修改文件：`docs/A2A接入设计.md`、`docs/A2A接入开发指令.md`、`docs/A2A接入执行文档.md`。
- 修改目的：把审查指出的线格式、默认等待、上下文核对、事件字段、取消、重启、错误体和 Schema 边界写成同一套设计。
- 接口变化：没有修改运行代码，没有新增或改变 HTTP 接口。
- 测试结果：文档对照已完成。实现测试仍从第三节点开始。

## 第五节点 业务适配

协议线格式尚未选定，本节点只实现工人载荷和现有问答之间的转换。没有新增路由，没有改 `answer_question` 和现有 invoke 接口。

`app/a2a/adapter.py` 的 `adapt_worker` 接收工人 `data`：

- 校验 `schema`、`actor.user_id`、`contract` 和现有 `StepInput`。`step_input` 中的未登记字段忽略。`card_reply` 和信封 `task_id` 不进入问答。
- 调用 `answer_question`，传入 `ontology_pack`。测试可以替换这个调用。
- 结果写入工人输出 `lng.station.worker.output/v1`：`status`、`output`、`progress`、`speech`、`options`、`delegate_to`。
- `answer_status=out_of_scope` 写成 `need_delegate`，`delegate_to` 取 `suggest_intent`。`need_clarify` 的任务结果仍是完成，选项只取同时有 `id` 和 `label` 的卡片。
- 问答失败或抛错时，任务结果为 `failed`。`kingbase_unavailable` 原样保留。完成态缺少对象形式的 `output`、未知状态和其他错误内容改为 `worker_failed`，不保留上游错误文本。`data` 不是对象时抛出 `WorkerInputError`。
- `task_outcome` 只用语义名 `completed` 和 `failed`。A2A 的 `TASK_STATE_*` 或初稿短名留到协议出口再映射。

### 节点交付记录

- 修改文件：`app/a2a/__init__.py`、`app/a2a/adapter.py`、`tests/test_a2a_adapter.py`、`docs/A2A/A2A接入执行文档.md`。
- 修改目的：在不绑定 A2A 线格式的前提下，把知识问答结果转换成工人输出。
- 接口变化：没有新增或改变 HTTP 接口。
- 测试结果：`tests.test_a2a_adapter` 11 项通过，`tests.test_agent_invoke` 6 项通过。审查指出的完成态缺 `output`、失败文本泄漏和非对象入参已补测。

## 第六节点 任务状态机

`app/a2a/machine.py` 的 `TaskMachine` 按设计第 6、7 节执行转移。状态值使用语义名 `submitted`、`working`、`input-required`、`completed`、`failed`、`canceled`、`rejected`。本模块不输出 A2A 报文，因此还没有写成 `TASK_STATE_*`。

一次新任务先 `begin` 到 `submitted` 并占用 `messageId`，再 `start` 到 `working`。之后 `finish` 写入适配层给出的 `task_outcome` 和工人产物。`need_clarify`、`need_delegate` 仍体现在产物 `status` 上，任务状态是 `completed`。

- 同一个 `messageId` 返回原任务，不第二次执行。
- 只有 `input-required` 接受新的 `messageId` 并回到 `working`。`contextId` 不一致时拒绝，任务不变。
- `submitted` 或 `working` 上的另一条新消息拒绝。终态不重新打开。
- 取消立即变成 `canceled`。之后到达的 `finish` 丢弃产物，不改回完成。再次取消保持 `canceled`。已完成或失败的任务不能取消。
- `recover_interrupted` 只把残留的 `submitted` 和 `working` 写成失败，并附上 `interrupted_by_restart` 产物。`input-required` 和终态不动。

当前问答不会进入 `input-required`。状态机保留 `request_input`，供以后需要停在原任务上等人时使用。

本步没有 SQLite，没有 SSE，也没有把结果码映射成 HTTP。

### 节点交付记录

- 修改文件：`app/a2a/machine.py`、`app/a2a/__init__.py`、`tests/test_a2a_machine.py`、`docs/A2A/A2A接入执行文档.md`。
- 修改目的：把任务转移、幂等、取消后丢弃结果和重启回收做成可单测的状态机。
- 接口变化：没有新增或改变 HTTP 接口。
- 测试结果：`tests.test_a2a_machine` 10 项通过。连同 `tests.test_a2a_adapter` 11 项和 `tests.test_agent_invoke` 6 项，共 27 项通过。

## 后续入口

协议版本选定后，再实现 Agent Card、Message、Task、Artifact 模型和五个接口。状态机保持语义名，由协议出口映射成选定版本的枚举。持久化接在 `TaskMachine` 的同一次转移上。

## 更新记录

| 日期 | 更新内容 |
| --- | --- |
| 2026-11-26 | 建立执行文档，完成第一节点的现状盘点、差异分析和输入文档一致性复核 |
| 2026-11-26 | 补齐 Agent Card、编号、Message/Artifact、SSE、状态映射、降级和取消规则，并完成逐项复核 |
| 2026-11-26 | 完成第二节点设计：模块划分、协议模型、状态机、SQLite 存储和业务映射 |
| 2026-11-27 | 按审查修订线格式、`returnImmediately`、`contextId`、SSE 字段、取消、重启、错误体和 Schema 边界；第三节点仍未开始 |
| 2026-11-27 | 完成第五节点业务适配：工人载荷校验、问答结果转换和 `need_delegate` 映射；未实现协议路由 |
| 2026-11-27 | 收紧适配结果：完成态缺少对象 `output`、不稳定错误和未知状态改为 `worker_failed`；非对象入参抛出 `WorkerInputError` |
| 2026-11-27 | 完成任务状态机：语义状态转移、`messageId` 幂等、取消后丢弃完成结果、重启回收未结束任务；未做持久化和协议路由 |

