# A2A 接入执行文档

## 文档用途

本文件记录安全经验知识智能体接入 A2A Server 的执行状态、工作节点、验证证据、风险和后续动作。每完成一个实质工作节点就更新一次。

执行依据见 [A2A接入开发指令.md](A2A接入开发指令.md)。

## 当前状态

更新时间：2026-11-26

当前工作节点：第一节点，现有架构与 A2A 接入差异分析

整体状态：第一节点已完成，尚未修改 A2A 业务代码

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

1. A2A 路由使用根路径，还是在服务基址下增加 `/a2a` 前缀。讨论稿的接口表按根路径描述，示例 Agent Card 曾出现 `/a2a/rest`，实施前需要统一。
2. 任务存储使用本地 SQLite、KingbaseES 业务表，还是部署环境提供的独立存储。必须满足进程重启后可查询和恢复。
3. 开发环境是否启用 Bearer 鉴权，以及生产环境的 `securitySchemes`、密钥来源和轮换方式。
4. 业务输出 Schema 的最终字段是否直接沿用当前 `output`，以及 `need_clarify`、`need_delegate` 等状态的最终映射。
5. 取消任务时，如何让后台执行及时停止，并保证已持久化的 Artifact 和终态一致。

## 第一节点验证记录

本节点完成了以下检查：

- 检查 `app/main.py`、`app/agent_invoke.py`、`app/agent_graph.py` 和现有测试入口。
- 检查 `docs/接口说明.md`、`PLAN.MD`、A2A 接口标准初稿、场站接入方案和智能体设计文档。
- 检查仓库文件清单，确认当前没有 A2A Server 路由、任务存储模块或 SSE 实现。
- 检查 Git 工作区，发现已有未提交修改。本节点没有修改这些已有文件。
- 运行 `.\\.venv\\Scripts\\python.exe -m unittest discover -s tests -q`，共 70 项，68 项通过。剩余 2 项依赖 KingbaseES 容器，当前 Docker Linux 引擎未连接，未归因于本节点新增文档。
- 运行不依赖 KingbaseES 的现有测试组，共 41 项，全部通过：`test_agent_invoke`、`test_conclude`、`test_agent_graph`、`test_brain_page`、`test_ontology` 和 `test_keyword_modes`。

当前新增文件只有本执行文档和 [A2A接入开发指令.md](A2A接入开发指令.md)。

## 第二节点入口

下一节点输出 A2A 模块结构、协议数据模型、任务状态转换和任务存储接口设计，再进入代码实现。设计必须保留现有业务接口，并以 `messageId`、A2A `task.id`、Artifact 持久化和 SSE 断流恢复作为验收主线。

## 更新记录

| 日期 | 更新内容 |
| --- | --- |
| 2026-11-26 | 建立执行文档，完成第一节点的现状盘点和差异分析，记录现有测试基线 |

