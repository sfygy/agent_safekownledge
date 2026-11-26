# A2A 接入执行文档

## 文档用途

本文件记录安全经验知识智能体接入 A2A Server 的执行状态、工作节点、验证证据、风险和后续动作。每完成一个实质工作节点就更新一次。

执行依据见 [A2A接入开发指令.md](A2A接入开发指令.md)。

## 当前状态

更新时间：2026-11-26

当前工作节点：第一节点，现有架构与 A2A 接入差异分析及输入文档一致性复核

整体状态：第一节点已完成，文档一致性复核已完成，尚未修改 A2A 业务代码

| 节点 | 内容 | 状态 |
| --- | --- | --- |
| 1 | 现有架构、接口契约和 A2A 差异分析 | 已完成 |
| 2 | A2A 模块结构、协议模型和任务存储设计 | 待执行 |
| 3 | Agent Card、Message、Task、Artifact 模型 | 待执行 |
| 4 | 五个接口和 SSE 事件流 | 待执行 |
| 5 | A2A 业务适配层和 LangGraph 工作流对接 | 待执行 |
| 6 | 持久化、幂等、断流恢复和取消 | 待执行 |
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

## 第二节点入口

下一节点输出 A2A 模块结构、协议数据模型、任务状态转换和任务存储接口设计，再进入代码实现。设计必须保留现有业务接口，并以 `messageId`、A2A `task.id`、Artifact 持久化和 SSE 断流恢复作为验收主线。

## 更新记录

| 日期 | 更新内容 |
| --- | --- |
| 2026-11-26 | 建立执行文档，完成第一节点的现状盘点、差异分析和输入文档一致性复核 |
| 2026-11-26 | 补齐 Agent Card、编号、Message/Artifact、SSE、状态映射、降级和取消规则，并完成逐项复核 |

