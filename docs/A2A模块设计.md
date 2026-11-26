# A2A Server 模块设计

本文件是 [A2A接入开发指令.md](A2A接入开发指令.md) 第二节点的设计产出，作为后续 Agent Card、Message、Task、Artifact、SSE、任务存储和端到端验收的实现依据。

- 设计日期：2026-11-26
- 适用版本：A2A 1.0 HTTP+JSON/REST
- 当前范围：一期五个接口，不实现 JSON-RPC、gRPC、Push Notifications、Task 列表和 Resubscribe

## 1. 结论摘要

1. 新增独立包 `app/a2a/`，作为 A2A 通信适配层，不改写 `app/query.py`、`app/agent_invoke.py` 和 `app/agent_graph.py` 的知识问答逻辑。
2. 五个接口挂在服务根路径，路径与项目初稿一致：`/.well-known/agent-card.json`、`/message:send`、`/message:stream`、`/tasks/{id}`、`/tasks/{id}:cancel`。
3. 任务和 Artifact 使用本地 SQLite 持久化，默认 `data/a2a_tasks.sqlite3`。任务执行与 SSE 响应解耦，SSE 断开不取消任务。
4. 任务执行使用线程池和后台任务；SSE 通过进程内事件订阅推送。Artifact 在推送 `artifactUpdate` 前先提交数据库。
5. 输入同时接受项目初稿和 A2A 1.0 官方字段；输出通过 `A2A_WIRE_PROFILE` 选择 `project`（默认，匹配初稿）或 `canonical`（严格 1.0）。该配置是联调兼容层，待大脑客户端升级后可去掉 `project` 分支。
6. 取消采用协作式语义：任务立即进入 `canceled`，后台结果被丢弃；不强制杀死正在执行的线程。进程重启时，未完成的 `submitted`/`working` 任务标记为 `failed`，不做不可靠的自动续跑。

## 2. 协议基线差异与兼容策略

仓库中的《大脑接入异构智能体接口标准_A2A初稿》使用 A2A 1.0 的传输形态（HTTP+JSON、SSE、Task/Artifact），但部分 JSON 字段仍是 0.3 代写法。官方 1.0 已把 Part 的 `kind` 判别字段移除，并把 TaskState、Role 改为 `TASK_STATE_*`、`ROLE_*` 形式。

| 协议对象 | 项目初稿写法 | A2A 1.0 官方写法 | 本服务处理 |
| --- | --- | --- | --- |
| Part | `{"kind":"data","mediaType":"application/json","data":{...}}` | `{"data":{...},"mediaType":"application/json"}` | 输入两者都收；`kind` 可省略，出现时必须与内容一致；输出按 profile |
| TaskState | `working`、`input-required`、`completed` | `TASK_STATE_WORKING` 等 | 输入两者都收；内部统一短名；输出按 profile |
| Role | `user`、`agent` | `ROLE_USER`、`ROLE_AGENT` | 输入两者都收；输出按 profile |
| Agent Card | 顶层 `url`、`protocolVersion` | `supportedInterfaces[]` | `project` 同时输出两套；`canonical` 只输出 `supportedInterfaces` |
| 流事件 | `task`、`statusUpdate`、`artifactUpdate` | 同名包装 | 一致 |
| 流结束 | 终态后关流 | 终态后关流；1.0 已移除 `final` | 不输出 `final` |
| `message:send` | `{"task":{...}}` | `{"task":{...}}` 或 `{"message":{...}}` | 本服务始终返回 `task` |

### 2.1 兼容 profile

`A2A_WIRE_PROFILE` 控制出站 JSON：

- `project`（默认）：Part 带 `kind`，状态用短名，角色用 `user`/`agent`，Agent Card 同时有 `url`、`protocolVersion` 和 `supportedInterfaces`。这是给当前大脑客户端的联调口径。
- `canonical`：Part 不带 `kind`，状态用 `TASK_STATE_*`，角色用 `ROLE_*`，Agent Card 只保留官方字段。这是给标准 A2A 1.0 客户端和后续升级的口径。

请求解析不受 profile 影响，始终同时接受两套写法。已持久化任务保留创建时的序列化结果，GET 不会因为运行中修改 profile 而改变历史 Artifact 的形状。

### 2.2 不做的事

- 不把业务入参/出参 JSON Schema 放进 Agent Card 的 `extensions`；Schema 只存在场站注册表。
- 不引入项目自定义的 A2A 字段。`kind`、短状态名和顶层 `url` 都是初稿已有的兼容字段，不是新增协议。
- 不支持 0.2 的嵌套 `file` Part；一期只接受 `text`、`data`、`raw`、`url` 四种平铺内容。

## 3. 模块结构

```text
app/a2a/
  __init__.py        导出协议模型和建卡函数
  models.py          Agent Card、Message、Part、Task、Artifact、事件、请求/响应模型
  card.py            Agent Card 工厂，按 profile 和环境生成
  config.py          A2A 专用配置读取
  errors.py          A2A 错误类型、HTTP 映射和异常处理器
  store.py           SQLite 任务存储、幂等索引、事件日志、事务
  events.py          进程内订阅与事件分发
  adapter.py         data Part 与业务信封的转换、业务状态到 A2A 状态的映射
  service.py         任务创建、执行、取消、等待、恢复和快照
  security.py        可选 Bearer 鉴权
  routes.py          五个接口、SSE、版本头依赖
```

依赖方向：

```text
routes -> service -> store / adapter / events
routes -> card / security / errors
service -> models / store / adapter / events
adapter -> agent_invoke / models
models 不依赖业务模块
```

`app/main.py` 只负责创建 A2A 服务、挂载路由和关闭线程池。现有业务路由保持不变。

## 4. 协议数据模型

模型使用 Pydantic v2，字段命名同时接受 camelCase 和 snake_case。请求模型允许忽略未知字段，避免大脑侧新增字段导致 400；已知字段做严格校验。

### 4.1 核心对象

| 模型 | 关键字段 | 校验规则 |
| --- | --- | --- |
| `Part` | `kind`、`text`、`data`、`raw`、`url`、`filename`、`mediaType`、`metadata` | `text`/`data`/`raw`/`url` 四选一；`kind` 出现时必须匹配；`data` 允许 JSON null |
| `Message` | `messageId`、`role`、`parts`、`contextId`、`taskId`、`referenceTaskIds` | `messageId` 非空；`parts` 至少一个；role 接受两套枚举 |
| `TaskStatus` | `state`、`message`、`timestamp` | state 接受两套枚举；timestamp 为 RFC3339 |
| `Task` | `id`、`contextId`、`status`、`artifacts`、`history` | `id` 由服务端生成；`contextId` 必填 |
| `Artifact` | `artifactId`、`name`、`parts`、`metadata` | `artifactId` 在任务内唯一；`parts` 至少一个 |
| `TaskStatusUpdateEvent` | `taskId`、`contextId`、`status`、`metadata` | 不输出 1.0 已移除的 `final` |
| `TaskArtifactUpdateEvent` | `taskId`、`contextId`、`artifact`、`append`、`lastChunk`、`metadata` | 默认 `append=false`、`lastChunk=true` |
| `StreamResponse` | `task`、`message`、`statusUpdate`、`artifactUpdate` | 恰好一个字段非空 |
| `SendMessageRequest` | `message`、`configuration`、`metadata`、`tenant` | configuration 可省略 |
| `SendMessageConfiguration` | `acceptedOutputModes`、`historyLength`、`returnImmediately` | `historyLength >= 0` |
| `SendMessageResponse` | `task`、`message` | 本服务返回 `task` |
| `CancelTaskRequest` | `id`、`metadata`、`tenant` | 路径 id 优先；请求体可为空对象 |

### 4.2 Agent Card

`GET /.well-known/agent-card.json` 返回静态能力声明：

```json
{
  "name": "LNG 安全经验知识库智能体",
  "description": "面向 LNG 场站安全经验知识库的检索、证据核对与问答智能体。",
  "version": "0.1.0",
  "protocolVersion": "1.0",
  "url": "http://127.0.0.1:8000",
  "supportedInterfaces": [
    {
      "url": "http://127.0.0.1:8000",
      "protocolBinding": "HTTP+JSON",
      "protocolVersion": "1.0"
    }
  ],
  "capabilities": {
    "streaming": true,
    "pushNotifications": false
  },
  "defaultInputModes": ["application/json"],
  "defaultOutputModes": ["application/json"],
  "skills": [
    {
      "id": "safety_experience_kb",
      "name": "安全经验知识问答",
      "description": "基于现行安全经验知识叶子回答条款、案例、概念和流程问题，并给出引用。",
      "tags": ["lng", "safety", "knowledge-base", "qa"],
      "examples": ["泄漏后怎么处置", "受限空间作业氧含量的合格范围是多少"],
      "inputModes": ["application/json"],
      "outputModes": ["application/json"]
    }
  ],
  "securitySchemes": {
    "bearer": {"type": "http", "scheme": "bearer"}
  },
  "security": [{"bearer": []}]
}
```

说明：

- `securitySchemes` 和 `security` 只在配置了 `A2A_AUTH_TOKEN` 时出现；本地开发默认不启用鉴权。
- `project` profile 同时保留顶层 `url`、`protocolVersion` 和 `supportedInterfaces`；`canonical` profile 去掉前两个字段。
- 响应头带 `Cache-Control: no-store`，避免大脑把缓存当活服务。

### 4.3 业务输入输出 Part

输入使用 `role=user` 的 Message，至少一个 `data` Part，`mediaType=application/json`，内容为：

```json
{
  "schema": "lng.station.worker.input/v1",
  "trace_id": "tr-c41b90aa",
  "actor": {"user_id": "u_zhang", "role": "main_operator", "org": "prod_ops"},
  "contract": {
    "intent": "safety_knowledge_qa",
    "constraints": ["no_control_write", "hitl_before_platform_write"],
    "entity_binding": {},
    "risk_level": "L2"
  },
  "step_input": {
    "mode": "answer",
    "question": "泄漏后怎么处置",
    "question_type": "流程步骤类",
    "entities": {"work_type": [], "object_ids": []},
    "ontology_pack": {"posts": [], "equipment": [], "leaf_ids": []},
    "prior_turn": null
  }
}
```

约束：

- `schema` 必须为 `lng.station.worker.input/v1`。
- `actor.user_id` 必填；`role`、`org` 只记日志，不参与业务判断。
- `step_input.question` 必填且非空；`mode` 缺省按 `answer`，只接受 `answer`/`slice`。
- `contract` 只用于记录和红线检查，不传入知识检索逻辑。
- 不接受把 `card_reply` 原样塞进 `data`；恢复请求仍使用同一 `step_input` 结构。
- 非法输入在创建任务前返回 HTTP 400，不产生空任务。

输出放进 Artifact 的 `data` Part：

```json
{
  "schema": "lng.station.worker.output/v1",
  "status": "completed",
  "output": {},
  "progress": {"link": "", "milestone": "", "percent": 0},
  "speech": "",
  "options": [],
  "delegate_to": null
}
```

字段来源：

| 输出字段 | 来源 |
| --- | --- |
| `status` | `invoke_agent` 返回的 `status`；`need_clarify`、`need_delegate` 原样保留 |
| `output` | `invoke_agent` 的 `output` |
| `progress` | 当前恒为 `{"link":"","milestone":"","percent":0}` |
| `speech` | `invoke_agent` 的 `speech` |
| `options` | 当前恒为 `[]`；后续若业务返回结构化选项再接入 |
| `delegate_to` | 业务结果显式提供时透传，否则 `null` |

## 5. 任务状态机

### 5.1 状态

| 内部状态 | 含义 | 终态 |
| --- | --- | --- |
| `submitted` | 任务已持久化，等待执行 | 否 |
| `working` | 后台正在执行 | 否 |
| `input-required` | 需要人补充信息 | 否（本服务一期不产生） |
| `completed` | 任务完成，Artifact 可读 | 是 |
| `failed` | 任务失败 | 是 |
| `canceled` | 已取消 | 是 |
| `rejected` | 保留，一期不产生 | 是 |
| `auth-required` | 保留，一期不产生 | 否 |

### 5.2 转换

```text
创建 -> submitted -> working -> completed
                             -> failed
                             -> canceled
                             -> input-required

submitted -> canceled
input-required -> canceled
终态 -> 终态（重复取消/重复查询幂等，不重新执行）
```

- 只有 `submitted`、`working`、`input-required` 可以转 `canceled`。
- `completed`、`failed`、`canceled`、`rejected` 为终态；终态任务收到新的 `messageId` 时返回冲突错误，不重新执行。
- 同一 `messageId` 的重发不是新消息，直接返回已有任务。
- 状态每次变化都写 `status_json` 和 `updated_at`，并追加一条事件记录。

### 5.3 业务状态映射

| 业务 `status` | A2A Task 状态 | Artifact `status` | 说明 |
| --- | --- | --- | --- |
| `completed` | `completed` | `completed` | 正常完成 |
| `failed` | `failed` | `failed` | 业务失败也持久化 Artifact，便于排障 |
| `need_clarify` | `completed` | `need_clarify` | 按初稿第 4.2 节 |
| `need_delegate` | `completed` | `need_delegate` | 由大脑再派，不当成功验收 |
| `waiting_hitl` | `input-required` | 不生成 | 一期不产生 |
| 未知值 | `failed` | `failed` | 防御性归一 |

注意：A2A Task 状态与 Artifact 业务态不能混写；`need_clarify` 和 `need_delegate` 时 Task 仍是 `completed`。

### 5.4 取消

- `POST /tasks/{id}:cancel` 在一个 `BEGIN IMMEDIATE` 事务中读取并更新任务。
- 任务不存在返回 404。
- 终态任务直接返回当前 Task，重复取消视为成功。
- 非终态任务立即写 `canceled`，写入状态事件，关闭 SSE。
- 正在执行的业务调用无法安全强杀，采用协作式取消：后台线程返回后检查数据库状态，若已是 `canceled` 则丢弃结果，不写 Artifact、不覆盖终态。
- 取消的可见延迟为一次业务调用的剩余时间；接口本身的返回是立即的。

### 5.5 进程重启

- 启动时扫描 `submitted`/`working` 任务，将其转为 `failed`，状态消息为「服务重启，任务未完成；请用新的 messageId 重试」。
- 不自动续跑：现有 LangGraph 是无检查点的一次性问答，自动重放可能重复检索或产生不一致结果。
- 已持久化的 Artifact 保留；`completed`、`failed`、`canceled`、`input-required` 原样可查。

## 6. 任务存储

### 6.1 选型

一期使用 SQLite：

- Python 标准库自带，不新增部署依赖。
- 单文件持久化，满足进程重启后查询、幂等和 Artifact 一致性。
- WAL 模式支持“一个写事务 + 多个读连接”，适合本服务低并发任务量。
- 不直接写 KingbaseES：任务存储是 A2A 协议层数据，不应和知识叶子业务表耦合并受其可用性影响。后续如需集中存储，可替换 `TaskStore` 实现。

### 6.2 表结构

```sql
CREATE TABLE IF NOT EXISTS a2a_tasks (
    id              TEXT PRIMARY KEY,
    context_id      TEXT NOT NULL,
    state           TEXT NOT NULL,
    status_json     TEXT NOT NULL,
    artifacts_json  TEXT NOT NULL DEFAULT '[]',
    trace_id        TEXT,
    actor_json      TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_a2a_tasks_state
    ON a2a_tasks(state, updated_at);

CREATE TABLE IF NOT EXISTS a2a_messages (
    message_id      TEXT PRIMARY KEY,
    task_id         TEXT NOT NULL,
    role            TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_a2a_messages_task
    ON a2a_messages(task_id, created_at);

CREATE TABLE IF NOT EXISTS a2a_events (
    task_id         TEXT NOT NULL,
    seq             INTEGER NOT NULL,
    event_type      TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (task_id, seq)
);

CREATE TABLE IF NOT EXISTS a2a_meta (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL
);
```

连接参数：

```text
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA busy_timeout=5000;
PRAGMA foreign_keys=ON;
```

每次操作使用独立连接，避免跨线程共享连接。写操作使用 `BEGIN IMMEDIATE`，读快照使用单条只读事务。

### 6.3 幂等规则

- `a2a_messages.message_id` 是主键。创建任务和插入消息在同一事务内完成；并发重发只有一个事务能插入成功。
- 已存在 `messageId`：
  - 同一任务：返回已有 Task，不重复执行。
  - 不同任务：返回 409，不把消息挂到别的任务。
- 请求带 `message.taskId` 但任务不存在：404，不新建任务。
- 请求带 `message.taskId` 且任务是终态：若是同 `messageId` 重发，返回已有 Task；否则 409。
- 请求带 `message.taskId` 且任务在 `working`：409，避免同一任务并发执行。
- 请求带 `message.taskId` 且任务在 `input-required`：一期返回 409，保留后续多轮恢复扩展点。

### 6.4 Artifact 一致性

- 任务结果先写 Artifact，再写终态，两者在同一事务中提交。
- 提交成功后才向 SSE 发布 `artifactUpdate`；因此任何已推送的 Artifact 一定已落库。
- `GET /tasks/{id}` 直接读取 `artifacts_json`，与最后一帧完整 Artifact 一致。
- 一期每个任务一个 Artifact（`artifactId=out-1`）；重复更新按 ID 覆盖，不追加半成品。
- 取消和完成竞争时由 SQLite 写锁串行化：取消先到则完成事务回滚；完成先到则取消返回终态。

### 6.5 快照与事件序号

`get_snapshot(task_id)` 在同一个读事务中返回：

- `a2a_tasks` 当前行；
- `a2a_events` 中该任务的最大 `seq`。

SSE 路由先注册订阅者，再读取快照和 `last_seq`。注册后产生的事件都在队列中，且 `seq > last_seq`，避免“快照与订阅之间丢帧”或重复推送。

## 7. 执行与 SSE

### 7.1 `message:stream` 时序

```text
1. 校验 A2A-Version、鉴权、请求体
2. 解析 data Part，校验业务入参
3. 事务：按 messageId 去重 / 创建 Task / 写消息
4. 注册订阅者
5. 读取 Task 快照和 last_seq
6. SSE 第一帧：{"task": {...}}（含 task.id）
7. 后台线程启动或已存在：
   - 推 statusUpdate(working, "正在检索与核对")
   - 业务执行
   - 事务：写 Artifact + completed/failed
   - 推 artifactUpdate（已落库）
   - 推 statusUpdate(completed/failed)
   - 关流
8. 客户端断开：注销订阅者，任务继续执行
```

第一帧必须是带 `id` 的 `task`，不能是 message-only。任务已终态时，第一帧后直接关流。

### 7.2 SSE 格式

```text
HTTP/1.1 200 OK
Content-Type: text/event-stream
Cache-Control: no-cache
Connection: keep-alive
X-Accel-Buffering: no

data: {"task":{"id":"...","contextId":"...","status":{"state":"working"}}}

data: {"statusUpdate":{"taskId":"...","contextId":"...","status":{"state":"working","message":{"role":"agent","parts":[{"kind":"text","text":"正在检索与核对"}]}}}}

data: {"artifactUpdate":{"taskId":"...","contextId":"...","artifact":{"artifactId":"out-1","parts":[{"kind":"data","mediaType":"application/json","data":{...}}]}}}

data: {"statusUpdate":{"taskId":"...","contextId":"...","status":{"state":"completed"}}}
```

- 每帧一个 `data:`，内容是一个 `StreamResponse`，恰好一个字段非空。
- 不输出 `event:` 和 `id:`，与初稿示例一致；1.0 不要求。
- 空闲时每 `A2A_STREAM_KEEPALIVE_SECONDS`（默认 15 秒）发一行 `: keep-alive` 注释。
- `artifactUpdate` 使用 `lastChunk=true`，不发半成品。

### 7.3 断流与重复请求

- 客户端断开只注销订阅，不调用取消；后台任务继续，Artifact 正常落库。
- 断流后大脑用 `GET /tasks/{id}` 取终态和完整 Artifact。
- 同一 `messageId` 再次 `message:stream`：不新建任务，第一帧返回当前 Task；任务未终态则继续订阅新事件，终态则关流。
- 同一 `messageId` 再次 `message:send`：返回当前 Task，不重复执行。
- 一期不实现 `POST /tasks/{id}:subscribe`，不重放历史事件；断流恢复以 `GET /tasks/{id}` 为准。

### 7.4 `message:send`

- `returnImmediately=true`：创建/复用任务后立即返回 `{"task": snapshot}`。
- `returnImmediately=false`（默认）：创建后等待任务到达终态或 `input-required`，再返回 Task；客户端断开不影响后台任务。
- 等待使用进程内完成事件，不轮询数据库；服务重启后没有内存事件，直接按数据库当前状态返回。
- 与流式接口共用同一任务服务，不产生第二套状态。

## 8. 业务适配

### 8.1 输入转换

`adapter.parse_message(message)` 从 `data` Part 提取业务载荷，转换成 `AgentInvokeRequest`：

| A2A | 业务字段 | 说明 |
| --- | --- | --- |
| `Task.id` | `task_id` | 仅内部调用使用，不把大脑信封号写进 A2A id |
| `Message.messageId` | `request_id` | 幂等键 |
| `data.trace_id` | `trace_id` | 缺失时生成 `a2a-{task_id}` |
| `data.actor` | `actor` | 只要求 `user_id` |
| `data.step_input` | `step_input` | `mode` 缺省 `answer`；`question` 必填 |
| `data.contract` | 不传入业务 | 记录日志，保留红线约束 |

### 8.2 输出转换

`adapter.build_result(task, worker_result)`：

1. 归一业务 `status`。
2. 生成 `lng.station.worker.output/v1` 的 Artifact data。
3. 按第 5.3 节映射 Task 状态。
4. 生成简短 `TaskStatus.message`，不把长回答塞进状态文本。
5. `speech` 和 `output` 原样保留，`output` 必须是对象，否则置 `{}`。

### 8.3 错误边界

- 请求解析、Schema、`question` 为空等错误：HTTP 400，不创建任务。
- 业务依赖失败（如金仓不可用）：任务 `failed`，Artifact `status=failed`，`output.error` 保留稳定错误码；HTTP 流已经建立，不再改 HTTP 状态。
- 后台未捕获异常：任务 `failed`，状态消息「任务执行失败」，日志记录异常类型和 trace_id，不把堆栈写进 Artifact。
- 任务不存在：404；终态冲突：409；鉴权失败：401。

## 9. 路由、鉴权与配置

### 9.1 路由

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/.well-known/agent-card.json` | 公开 Agent Card，不要求版本头 |
| `POST` | `/message:send` | 非流式创建/恢复 |
| `POST` | `/message:stream` | SSE 创建/恢复，默认调用方式 |
| `GET` | `/tasks/{task_id}` | 查询 Task 和 Artifact，支持 `historyLength` |
| `POST` | `/tasks/{task_id}:cancel` | 取消任务，请求体可为空 |

- 所有 `/message:*`、`/tasks/*` 请求要求 `A2A-Version: 1.0`；缺失或不在 1.0 主版本返回 400。
- 响应头回写 `A2A-Version: 1.0`。
- 路径挂在根路径，不额外加 `/a2a` 前缀；部署在反向代理子路径时用 `A2A_PUBLIC_BASE_URL` 生成 Agent Card 的 `url`，代理负责剥前缀。
- FastAPI 的 `/tasks/{id}:cancel` 路由按字面冒号匹配，需要在测试中覆盖。

### 9.2 鉴权

- `A2A_AUTH_TOKEN` 为空：本地开发开放，Agent Card 不声明鉴权。
- 设置后：`/message:*`、`/tasks/*` 要求 `Authorization: Bearer <token>`，使用 `secrets.compare_digest` 比较；Agent Card 保持公开。
- 失败返回 401，带 `WWW-Authenticate: Bearer`；不记录 token。
- Agent Card 同步声明 `securitySchemes.bearer` 和 `security`。

### 9.3 配置

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `A2A_DB_PATH` | `data/a2a_tasks.sqlite3` | SQLite 路径 |
| `A2A_WIRE_PROFILE` | `project` | `project` 或 `canonical` |
| `A2A_PUBLIC_BASE_URL` | 空，按请求推导 | Agent Card 的 `url` |
| `A2A_AUTH_TOKEN` | 空 | Bearer 鉴权密钥 |
| `A2A_WORKERS` | `4` | 后台执行线程数 |
| `A2A_TASK_TIMEOUT_SECONDS` | `0` | 业务执行等待上限，0 表示不额外限制 |
| `A2A_STREAM_KEEPALIVE_SECONDS` | `15` | SSE 心跳间隔 |
| `A2A_SEND_WAIT_SECONDS` | `0` | 阻塞式 `message:send` 的等待上限，0 表示一直等到终态 |

`data/` 加入 `.gitignore`，避免任务库和运行数据进版本库。

## 10. 错误与日志

### 10.1 HTTP 映射

| HTTP | 场景 | 正文 |
| --- | --- | --- |
| 400 | 版本头缺失/不合法、JSON 无效、Part/业务 Schema 错误 | `application/problem+json`，含 `status`、`detail`、可选 `errors` |
| 401 | Bearer 缺失或不匹配 | 同上，加 `WWW-Authenticate: Bearer` |
| 404 | task 不存在 | 同上 |
| 409 | 终态任务收到新消息、同一任务并发执行、messageId 冲突 | 同上 |
| 500 | 未捕获的服务端错误 | 稳定短消息，不返回堆栈 |

FastAPI 默认 422 只对 A2A 路径转换为 400；现有业务接口保持原行为。

### 10.2 日志

每条任务日志包含：

- `a2a_task_id`、`message_id`、`trace_id`
- 状态变化和事件类型
- 业务错误码和异常类型（不记录完整请求体、密钥、数据库连接串）

## 11. 测试与验收计划

### 11.1 模型层

- Part 四选一校验，`kind` 与内容一致；`data: null` 可序列化。
- 两套 TaskState、Role 写法都能解析。
- `project`/`canonical` 两种 profile 的 Message、Status、Task、事件、Agent Card 序列化。
- 非法事件（零个或多个 StreamResponse 字段）被拒绝。

### 11.2 存储与任务服务

- 创建任务、查询、状态转换。
- 同一 `messageId` 并发/重复提交只创建一个任务。
- Artifact 与 completed 同事务；取消竞争不会出现“已取消但仍有新 Artifact”。
- 断流后后台继续并可用 GET 取到结果。
- 取消进行中任务、重复取消、终态取消。
- 进程重启扫描未完成任务并标记 failed。

### 11.3 接口与端到端

- Agent Card 200、`streaming=true`、skills 和鉴权声明。
- 五个接口逐一验证。
- SSE 第一帧带 task.id；事件顺序 working -> artifactUpdate -> completed。
- 重复 messageId 不重复执行。
- 断开 SSE 后任务继续。
- 取消任务后 GET 返回 canceled。
- 模拟 A2A Client 完成端到端验收（第七节点）。

## 12. 一期不做

- Push Notifications、Webhook 回调。
- `GET /tasks` 列表。
- `POST /tasks/{id}:subscribe` 重新订阅和历史事件重放。
- JSON-RPC、gRPC 绑定。
- 进程重启后的自动续跑。
- `input-required` 之后的多轮恢复（保留状态和接口语义，暂不开放）。

## 13. 设计决策记录

| 编号 | 决策 | 理由 |
| --- | --- | --- |
| D1 | 五个接口挂根路径 | 与项目初稿接口表和“路径相对 Agent Card url”一致；子路径部署交给反向代理 |
| D2 | 任务存储用 SQLite | 无新增依赖、持久化、事务满足 Artifact/取消一致性；不绑定金仓可用性 |
| D3 | 双 wire profile | 初稿与官方 1.0 有字段代差；默认兼容大脑，保留严格 1.0 出口 |
| D4 | Artifact 与终态同事务 | 保证“推送前已落库”和取消/完成竞争的一致性 |
| D5 | 取消是协作式 | Python 线程无法安全强杀；立即置 canceled、丢弃迟到结果，避免破坏业务状态 |
| D6 | 重启未完成任务标 failed | 现有工作流无检查点，自动续跑不可靠；明确让大脑重试 |
| D7 | 开发环境默认不鉴权 | 现有接口无鉴权，先保证本地联调；生产用 `A2A_AUTH_TOKEN` 打开 |
| D8 | SSE 不实现事件重放 | 一期断流恢复走 `GET /tasks/{id}`，不实现 subscribe；降低复杂度 |
