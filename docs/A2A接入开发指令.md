# 安全经验知识智能体 A2A 接入开发指令

本文件整理自 ChatGPT 对话「文件分类建议」（conversation id：`6b07a386-93e8-83e8-9deb-ad78e14b35df`）中的开发指令，作为本仓库后续实现的工作口径。具体字段以仓库内的项目契约、A2A 讨论稿和正式规范复核结果为准。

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

项目一期使用 A2A 1.0 的 HTTP+JSON REST 绑定，并支持 SSE 流式通信。当前阶段不实现 JSON-RPC 或 gRPC，也不引入与项目标准冲突的自定义协议字段。

## ## 三、开发原则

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

Artifact 在发送 `artifactUpdate` 前必须持久化。大脑断开 SSE 后，通过 `GET /tasks/{id}` 读取同一任务和最后一份完整 Artifact。项目一期不使用 Push Notifications，智能体不向大脑发起回调。

## 七、执行要求

先阅读现有项目代码和指定文档，再修改代码。实施顺序采用 Agent Card、Message、Task、Artifact、SSE、任务持久化和端到端验收的模块顺序。

每个工作节点都要记录修改文件、修改目的、接口变化和测试结果。不得为了增加 A2A 而重写已经完成的知识检索业务逻辑。

