# A2A 接入设计

本文件是第二节点的设计基线。2026-11-27 按审查意见修订后，第三节点仍不开始编码。现有 `/v1` 业务接口、`/brain` 页面、知识检索和 LangGraph 问答图保持不动，A2A 只加在它们外面。现行实现以 [../A2A_1.0/A2A接入设计.md](../archive/A2A/A2A接入设计.md) 为准：本智能体的 `need_clarify` 进入 `TASK_STATE_INPUT_REQUIRED`，不把澄清写成任务完成。

执行记录见 [A2A接入执行文档.md](A2A接入执行文档.md)，口径见 [A2A接入开发指令.md](A2A接入开发指令.md)。字段以 A2A Specification 1.0.0 的 HTTP+JSON 绑定为准：<https://a2a-protocol.org/v1.0.0/specification/>。

## 1. 线格式

本服务只使用 A2A 1.0.0 HTTP+JSON 的现行线格式，不另做一套项目方言。

场站初稿里的示例写于 `kind` 判别字段和名片顶层 `url` 仍通行的时期。1.0.0 已去掉 `kind`，Part 由 `text`、`raw`、`url`、`data` 四者恰好出现一个来区分；名片用 `supportedInterfaces` 声明地址和版本；流事件携带 `contextId`；状态和角色使用 ProtoJSON 枚举名。本服务按这套格式收发。

| 初稿示例 | 本服务线格式 |
| --- | --- |
| `{ "kind": "data", "data": {}, "mediaType": "application/json" }` | `{ "data": {}, "mediaType": "application/json" }` |
| `{ "kind": "text", "text": "..." }` | `{ "text": "..." }` |
| `role` 为 `user` / `agent` | `ROLE_USER` / `ROLE_AGENT` |
| `state` 为 `working`、`completed`、`input-required`、`canceled` | `TASK_STATE_WORKING`、`TASK_STATE_COMPLETED`、`TASK_STATE_INPUT_REQUIRED`、`TASK_STATE_CANCELED` |
| 名片顶层 `url`、`protocolVersion` | `supportedInterfaces[0].url`、`supportedInterfaces[0].protocolVersion` |
| `securitySchemes.bearer` 使用 `type`/`scheme` | `httpAuthSecurityScheme.scheme` |
| `security` | `securityRequirements` |
| `statusUpdate` 只有 `taskId` | `taskId` 与 `contextId` 都要有 |
| `status.message` 可以没有 `messageId` | 服务端生成的 Message 必须带 `messageId` |

入站若在合法 Part 旁边多带 `kind`，按 1.0.0 对未知字段的处理忽略，响应该字段不再出现。只有 `kind`、没有 `text`/`raw`/`url`/`data` 的 Part 拒绝。`role=user` 和 `state=working` 这类短名拒绝，避免同时承认两套枚举。

资源路径相对于 `supportedInterfaces[0].url`。五个接口仍是：

| 方法 | 路径 |
| --- | --- |
| `GET` | `/.well-known/agent-card.json` |
| `POST` | `/message:stream` |
| `POST` | `/message:send` |
| `GET` | `/tasks/{id}` |
| `POST` | `/tasks/{id}:cancel` |

## 2. 设计决定

| 事项 | 决定 |
| --- | --- |
| 对外地址 | `A2A_PUBLIC_URL`，默认 `http://127.0.0.1:8000`，无尾部斜杠。生产环境使用 https 绝对地址 |
| 挂载点 | 取 `A2A_PUBLIC_URL` 的路径。默认路径为空，路由挂在应用根上 |
| 任务存储 | 本地 SQLite。KingbaseES 继续只存知识叶子 |
| 鉴权 | 配置 `A2A_BEARER_TOKEN` 后，四个任务接口校验 Bearer。拉名片保持公开 |
| 任务编号 | 服务端生成 `task.id`。客户端可以在新建时提供 `contextId`，服务端原样保存；不提供时由服务端生成 |
| `contextId` 核对 | 只带 `taskId` 时，从该任务读出 `contextId`。两者都带且不一致时返回 400，不生成新上下文，也不继续任务 |
| 幂等 | `messageId` 唯一。重复提交返回原任务，不第二次执行 |
| 续跑 | 新的 `messageId` 加原 `task.id`，仅当任务处于 `TASK_STATE_INPUT_REQUIRED` |
| `returnImmediately` | 缺省和 `false` 等待终态或中断态。只有显式 `true` 才立即返回。该字段对流式无效 |
| 范围外问题 | 现有 invoke 接口仍返回 `suggest_intent`。A2A Artifact 写成 `need_delegate` |
| 取消 | 请求到达时把可取消任务改为 `TASK_STATE_CANCELED`。正在执行的 `answer_question` 不能从内部打断，返回值丢弃，不得改回完成态 |
| 进程重启 | 启动时处理 `TASK_STATE_SUBMITTED` 和 `TASK_STATE_WORKING`：先写入失败 Artifact，再标 `TASK_STATE_FAILED` |
| 工作中重连 | 同一 `messageId` 再次 `message:stream`，先发当前快照，再转发后续事件。不实现 `:subscribe` |
| 一期排除 | Push、任务列表、Extended Agent Card、`:subscribe`、Webhook、JSON-RPC、gRPC |

## 3. 模块结构

新增包 `app/a2a/`，由 `app/main.py` 挂载路由。`app/query.py`、`app/agent_graph.py` 和 `app/agent_invoke.py` 不改调用方向。

| 文件 | 职责 |
| --- | --- |
| `app/a2a/models.py` | 1.0.0 的 Agent Card、Message、Part、Task、Artifact 和流事件 |
| `app/a2a/errors.py` | 第 12 节的 HTTP 与 `google.rpc.Status` 错误体 |
| `app/a2a/card.py` | 组装名片，地址来自 `supportedInterfaces` |
| `app/a2a/auth.py` | 校验 Bearer，不把令牌写入日志 |
| `app/a2a/store.py` | `TaskStore` 和 `SqliteTaskStore` |
| `app/a2a/service.py` | 建任务、幂等、上下文核对、查询、取消、重启回收 |
| `app/a2a/adapter.py` | 工人 `data` 与现有问答入参、Artifact.data 的转换 |
| `app/a2a/worker.py` | 后台执行；调用前后检查取消，调用途中不杀线程 |
| `app/a2a/events.py` | 编码带 `contextId` 的 SSE 帧，并向同一任务的多条流广播 |
| `app/a2a/router.py` | 五个 HTTP 入口 |

配置加到 `app/config.py`：`a2a_public_url`、`a2a_sqlite_path`、`a2a_bearer_token`、`a2a_send_wait_seconds`。默认数据库文件是 `data/a2a_tasks.sqlite`。实现时把 `data/*.sqlite` 加入 `.gitignore`。

测试不依赖 KingbaseES：

| 测试文件 | 覆盖 |
| --- | --- |
| `tests/test_a2a_models.py` | Part 四选一、枚举名、名片 `supportedInterfaces` 和 `skills[].description` |
| `tests/test_a2a_store.py` | 重启后可读到失败 Artifact |
| `tests/test_a2a_service.py` | 幂等、`contextId` 不一致、取消后丢弃结果、阻塞与立即返回 |
| `tests/test_a2a_routes.py` | 五个接口、SSE 首帧、同一 `messageId` 重连、错误体 |

## 4. 名片

本地默认名片：

```json
{
  "name": "安全经验知识库",
  "description": "检索安全经验知识，核对证据并回答知识问题",
  "version": "0.1.0",
  "supportedInterfaces": [
    {
      "url": "http://127.0.0.1:8000",
      "protocolBinding": "HTTP+JSON",
      "protocolVersion": "1.0"
    }
  ],
  "capabilities": { "streaming": true, "pushNotifications": false },
  "defaultInputModes": ["application/json"],
  "defaultOutputModes": ["application/json"],
  "skills": [
    {
      "id": "safety_experience_kb",
      "name": "安全经验知识问答",
      "description": "根据问句检索现行安全条款、案例和定义，核对原文后返回答案和出处",
      "tags": ["knowledge_qa", "safety"],
      "inputModes": ["application/json"],
      "outputModes": ["application/json"]
    }
  ]
}
```

`name`、`description`、`version`、`supportedInterfaces`、`capabilities`、`defaultInputModes`、`defaultOutputModes`、`skills` 必填。每个 skill 都有 `id`、`name`、`description`、`tags`。名片不写顶层 `url` 和顶层 `protocolVersion`，也不写业务 JSON Schema。

配置 Bearer 时增加：

```json
{
  "securitySchemes": {
    "bearer": { "httpAuthSecurityScheme": { "scheme": "Bearer" } }
  },
  "securityRequirements": [{ "bearer": [] }]
}
```

未配置令牌时不写这两项。响应头固定 `Cache-Control: no-store`。`GET /health` 仍只给本服务运维使用。

部署到子路径时只改 `A2A_PUBLIC_URL`，例如 `https://station.local/services/safety-kb`。挂载前缀是它的路径，接口仍是上表中的标准相对路径。

## 5. 协议模型

请求接受 `Content-Type: application/json` 和 `application/a2a+json`。任务接口要求头 `A2A-Version: 1.0`。

### 5.1 Message

`/message:stream` 与 `/message:send` 共用 `message`：

| 字段 | 规则 |
| --- | --- |
| `messageId` | 必填，非空，由消息创建方提供 |
| `role` | 入站必须是 `ROLE_USER` |
| `taskId` | 缺省或空字符串表示新建。非空必须是已有 `task.id` |
| `contextId` | 新建时可选。提供则原样作为该任务的上下文；不提供则服务端生成。续跑时若提供，必须与任务上的值相同 |
| `parts` | 至少一个内容字段为 `data`、且 `mediaType` 为 `application/json` 的 Part |

`configuration.returnImmediately` 只作用于 `/message:send`。缺省按 `false`。

`data` 对象是场站工人输入，不是 A2A 协议字段：

| 字段 | 规则 |
| --- | --- |
| `schema` | 必填，一期接受 `lng.station.worker.input/v1` |
| `trace_id` | 可选，只记日志 |
| `actor.user_id` | 必填，非空。`role`、`org` 原样保存 |
| `contract` | 必填对象 |
| `step_input` | 必填对象 |

Part 必须恰好包含 `text`、`raw`、`url`、`data` 之一。`raw` 是 base64，解码后不超过 2 MiB。`url` 只保存，一期不下载。出现 `card_reply` 时返回 400。校验失败发生在写任务之前。

### 5.2 注册表 Schema 与 StepInput

Agent Card 不放 JSON Schema。大脑注册表按 `agent_id=safety_experience_kb` 定义业务字段，当前注册内容就是现有 `StepInput`：

| 字段 | 本期规则 |
| --- | --- |
| `mode` | 必填，`answer` 或 `slice` |
| `question` | 必填，非空 |
| `question_type`、`entities`、`ontology_pack`、`prior_turn` | 可选，缺省按现有模型 |

这组字段属于适配层，不属于 `app/a2a/models.py` 的协议对象。协议模型只约束 Part 和 Message。适配层再校验上表。`step_input` 里未列出的字段忽略，不写回名片。注册表以后新增字段时，先改适配层和它的测试，不改 A2A 对象。

出参同样分开：Artifact 的外壳遵守 1.0.0，`data` 内部才是 `lng.station.worker.output/v1`。

### 5.3 Task、状态消息和 Artifact

任务对象包含 `id`、`contextId`、`status`、`artifacts`。`historyLength` 缺省或为 0 时不带 `history`；大于 0 时最多返回这么多条已规范化的 Message。

`status.state` 只使用 `TASK_STATE_SUBMITTED`、`TASK_STATE_WORKING`、`TASK_STATE_INPUT_REQUIRED`、`TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_REJECTED`、`TASK_STATE_CANCELED`。

服务端写出的 `status.message` 是完整 Message：

| 字段 | 规则 |
| --- | --- |
| `messageId` | 服务端新生成的 UUID |
| `role` | `ROLE_AGENT` |
| `taskId`、`contextId` | 与所属任务相同 |
| `parts` | 恰好一个 `{ "text": "给现场看的短句" }` |

Artifact 外壳含 `artifactId` 和 `parts`。业务结果放在：

```json
{
  "data": {
    "schema": "lng.station.worker.output/v1",
    "status": "completed",
    "output": {},
    "progress": { "link": "", "milestone": "", "percent": 0 },
    "speech": "",
    "options": [],
    "delegate_to": null
  },
  "mediaType": "application/json"
}
```

`data.status` 只用 `completed`、`failed`、`need_clarify`、`need_delegate`。它和 `status.state` 分属两层。`options` 只从同时具备 `id` 和 `label` 的 `cards` 转换。

## 6. 状态迁移

新任务先落 `TASK_STATE_SUBMITTED` 并占用 `messageId`，随即改为 `TASK_STATE_WORKING`，然后才发送第一帧和调用问答。两步都在后台问答之前完成，因此崩溃窗口里两种状态都可能留下。

| 当前状态 | 事件 | 下一状态 |
| --- | --- | --- |
| 无 | 校验通过的新消息 | `TASK_STATE_SUBMITTED`，随后 `TASK_STATE_WORKING` |
| `TASK_STATE_WORKING` | 正常完成或改派 | `TASK_STATE_COMPLETED` |
| `TASK_STATE_WORKING` | 澄清 | `TASK_STATE_INPUT_REQUIRED` |
| `TASK_STATE_WORKING` | 问答失败、抛错或重启回收 | `TASK_STATE_FAILED` |
| `TASK_STATE_WORKING` 或 `TASK_STATE_SUBMITTED` | 取消 | `TASK_STATE_CANCELED` |
| `TASK_STATE_INPUT_REQUIRED` | 匹配的新消息 | `TASK_STATE_WORKING` |
| `TASK_STATE_INPUT_REQUIRED` | 取消 | `TASK_STATE_CANCELED` |
| `TASK_STATE_CANCELED` | 再次取消 | 保持不变，HTTP 200 |
| `TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_REJECTED` | 取消 | 保持不变，HTTP 400 |

知识问答的澄清进入 `TASK_STATE_INPUT_REQUIRED`，业务态写在 Artifact.data。知识问答失败用 `TASK_STATE_FAILED`，不用 `TASK_STATE_REJECTED`。

## 7. 幂等、上下文、取消和重启

| 请求 | 处理 |
| --- | --- |
| 新 `messageId`，无 `taskId` | 新建任务。有 `contextId` 就沿用，没有就生成 |
| 已有 `messageId` | 返回原任务，不比较正文，不第二次执行 |
| 新 `messageId`，`taskId` 处于 `TASK_STATE_INPUT_REQUIRED`，上下文一致或省略 | 在原任务上继续 |
| 带了 `taskId` 和与任务不同的 `contextId` | HTTP 400，任务不变，不新建上下文 |
| `taskId` 不存在 | HTTP 404 |
| 新 `messageId`，任务仍是 `TASK_STATE_WORKING` 或 `TASK_STATE_SUBMITTED` | HTTP 400，不并行执行 |
| 新 `messageId`，任务已是终态 | HTTP 400，不重新打开 |

取消使用空对象或空体，只影响路径中的任务。可取消状态在拿到锁后立即写成 `TASK_STATE_CANCELED`，并写一条带 `messageId` 的状态消息。已经是 `TASK_STATE_CANCELED` 时返回 HTTP 200 和原任务。其余终态返回 HTTP 400，`reason` 为 `TASK_NOT_CANCELABLE`。

`answer_question` 是同步调用，进入之后不能安全地中止线程或图。取消的可见结果按这个顺序闭合：

1. 调用开始前发现已取消：不调用问答。
2. 调用已经开始：让这次调用返回，丢弃返回值。
3. 写 Artifact 和改完成态在同一把任务锁里。锁内若已是 `TASK_STATE_CANCELED`，不写入完成 Artifact，也不把状态改回 `TASK_STATE_COMPLETED`。
4. 取消之前已经提交的 Artifact 保留。查询看到的是取消态加上这些已提交产物。

因此，外部观察是取消立即生效；计算可能还要跑完当前这次问答，但它不能再改变任务终态。

进程启动时扫描 `TASK_STATE_SUBMITTED` 和 `TASK_STATE_WORKING`。每个任务在同一事务中先追加 Artifact，再改为 `TASK_STATE_FAILED`：

| Artifact.data 字段 | 值 |
| --- | --- |
| `status` | `failed` |
| `output.error` | `interrupted_by_restart` |
| `speech` | 任务因服务重启中断 |
| `options` | `[]` |
| `delegate_to` | `null` |

`TASK_STATE_INPUT_REQUIRED` 和已经终态的任务不动。客户端断开 SSE 不触发重启规则，后台线程继续。

## 8. 任务存储

SQLite 使用 WAL。单次状态迁移和“Artifact 加终态”放在同一事务、同一把锁里。

`tasks` 保存 `id`、`context_id`、`state`、`status_message_json`、`agent_id`、`trace_id`、`cancel_requested`、`error_code`、`created_at`、`updated_at`。`state` 存第 6 节的枚举名。

`messages` 以 `message_id` 为主键，保存所属 `task_id`、`role` 和规范化后的 Message。历史重放用这份规范化结果，不再把入站 `kind` 发回去。

`artifacts` 以 `task_id + seq` 为主键，保存 `artifact_id` 和完整 Artifact。

`events` 按 `task_id + seq` 记录已经提交的 `task` 快照、`statusUpdate` 和 `artifactUpdate`，供工作中的流从当前序号往后读。

存储层不保存 `Authorization` 和 Bearer。

## 9. 流式、重连和非流式

### 9.1 正常流

成功时 HTTP 200，`Content-Type: text/event-stream`。每一帧恰好包含 `task`、`statusUpdate`、`artifactUpdate` 之一。本服务不发送单独的 `message` 帧。

```text
data: {"task":{"id":"...","contextId":"...","status":{"state":"TASK_STATE_WORKING","message":{"messageId":"...","role":"ROLE_AGENT","taskId":"...","contextId":"...","parts":[{"text":"正在检索安全经验知识。"}]}},"artifacts":[]}}

data: {"artifactUpdate":{"taskId":"...","contextId":"...","artifact":{"artifactId":"...","parts":[{"data":{},"mediaType":"application/json"}]}}}

data: {"statusUpdate":{"taskId":"...","contextId":"...","status":{"state":"TASK_STATE_COMPLETED","message":{"messageId":"...","role":"ROLE_AGENT","taskId":"...","contextId":"...","parts":[{"text":"给现场看的短句"}]}}}}
```

`artifactUpdate` 入队前，对应 Artifact 已经提交。终态帧之后关闭这条流。`TASK_STATE_INPUT_REQUIRED` 也在状态帧之后关流。

短句同时放在 `status.message` 和 Artifact.data.`speech`。引用只放 Artifact.data.`output`。

### 9.2 工作中重连

同一任务可以有多条流。事件按 `events.seq` 顺序广播到当时仍打开的流。关闭其中一条不影响其他流，也不取消任务。

客户端用同一个 `messageId` 再次调用 `/message:stream` 时：

1. 不启动第二次问答。
2. 第一帧发送当前 Task 快照，包含 `id`、`contextId`、状态和已持久化的 `artifacts`。
3. 再发送该快照之后新产生的 `artifactUpdate` 和 `statusUpdate`。
4. 任务已经终态时，补最后一份 Artifact 事件和终态事件，然后关闭。

只有 `task.id`、没有原 `messageId` 时，用 `GET /tasks/{id}` 读取同一份快照。一期不注册 `POST /tasks/{id}:subscribe`。状态流文本在断线期间可以丢失，验收以已持久化的 Artifact 和任务状态为准。

### 9.3 `POST /message:send`

受理规则与流式相同。

| `returnImmediately` | 行为 |
| --- | --- |
| 缺省或 `false` | 等到 `TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_CANCELED`、`TASK_STATE_REJECTED`、`TASK_STATE_INPUT_REQUIRED` 之一，返回当时的 Task |
| `true` | 任务进入 `TASK_STATE_WORKING` 后立即返回。调用方再查询 |

等待超过 `A2A_SEND_WAIT_SECONDS`（默认 90）仍未进入上述状态时，返回 HTTP 504，任务继续跑，不另建任务。流式请求忽略该字段。降级调用要显式传 `true`，服务端不替调用方改写缺省值。

响应体是 `{ "task": { ... } }`。

### 9.4 查询

`GET /tasks/{id}` 返回 `id`、`contextId`、`status` 和 `artifacts`。最后一项 Artifact 与最后一次已提交的 `artifactUpdate` 相同。

## 10. 业务适配

适配层调用 `answer_question`，传入 `ontology_pack`。不调用现有 invoke HTTP，也不读取工人载荷里的信封号作为 A2A 任务号。

| 现有结果 | Task `state` | Artifact `status` | `delegate_to` |
| --- | --- | --- | --- |
| `completed`，且 `answer_status` 不是 `out_of_scope` | `TASK_STATE_COMPLETED` | `completed` | `null` |
| `completed`，`answer_status=out_of_scope` | `TASK_STATE_COMPLETED` | `need_delegate` | `suggest_intent` |
| `need_clarify` | `TASK_STATE_INPUT_REQUIRED` | `need_clarify` | `null` |
| `failed`，含知识库不可用 | `TASK_STATE_FAILED` | `failed` | `null` |
| 其他或抛错 | `TASK_STATE_FAILED` | `failed` | `null` |

任务建立之后的知识库失败仍让这条流保持 HTTP 200，Artifact.`output.error` 为 `kingbase_unavailable`。现有业务接口继续按自己的契约返回 HTTP 503。

## 11. 访问范围

本服务一期是单一信任域。配置了 Bearer 时，持有该令牌的调用方可以操作本进程里的全部 A2A 任务；未配置时，本地调用方视作同一个主体。`actor.user_id` 只记日志，不参与授权。

检查顺序是先鉴权，再读存储。未通过鉴权返回 401，不透露任务是否存在。未知任务返回 404。不提供任务列表，因此令牌不能用来枚举其他部署里的任务。这是本智能体的授权模型；按用户、岗位或场站拆分任务可见性不在本期。

## 12. 错误

错误体使用 HTTP 绑定的 `google.rpc.Status`：

```json
{
  "error": {
    "code": 400,
    "status": "FAILED_PRECONDITION",
    "message": "任务不能取消",
    "details": [
      {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": "TASK_NOT_CANCELABLE",
        "domain": "a2a-protocol.org"
      }
    ]
  }
}
```

`error.code` 使用 HTTP 状态数字。`reason` 不带 `Error` 后缀。`message` 和 `metadata` 不放令牌。

| 条件 | HTTP | `status` | `reason` |
| --- | --- | --- | --- |
| `A2A-Version` 缺失或不是 `1.0` | 400 | `FAILED_PRECONDITION` | `VERSION_NOT_SUPPORTED` |
| Part 媒体类型不受支持 | 400 | `INVALID_ARGUMENT` | `CONTENT_TYPE_NOT_SUPPORTED` |
| JSON、枚举、Part、上下文字段或 `card_reply` 不合法 | 400 | `INVALID_ARGUMENT` | `INVALID_ARGUMENT` |
| 终态上发送新消息，或非等待态上并行发送另一条消息 | 400 | `FAILED_PRECONDITION` | `UNSUPPORTED_OPERATION` |
| 取消已完成、失败或拒绝的任务 | 400 | `FAILED_PRECONDITION` | `TASK_NOT_CANCELABLE` |
| Bearer 失败 | 401 | `UNAUTHENTICATED` | `UNAUTHENTICATED` |
| 任务不存在 | 404 | `NOT_FOUND` | `TASK_NOT_FOUND` |
| 阻塞式 `message:send` 等待超时 | 504 | `DEADLINE_EXCEEDED` | `DEADLINE_EXCEEDED` |
| 存储或未预期异常 | 500 | `INTERNAL` | `INTERNAL` |

重复取消已取消任务返回 HTTP 200 和原任务，这是场站幂等规则。未注册的排除接口不实现；错误方法由 FastAPI 返回 405。本服务的流式接口可用，不主动返回 `UNSUPPORTED_OPERATION` 来表示流不可用。

## 13. 日志

每条任务日志包含 `agent_id`、`messageId`、`task.id`、`trace_id`、迁移后的 `state` 和 `reason`。不记录 `Authorization`、Bearer、模型 API Key 和数据库口令。

## 14. 后续节点

设计再次确认前不进入编码。确认后按这个顺序实现：

| 节点 | 实现内容 | 完成标准 |
| --- | --- | --- |
| 3 | `models.py`、`errors.py`、`card.py` | 名片含 `supportedInterfaces` 和 skill `description`；Part 与枚举按第 1 节校验；尚无路由 |
| 4 | `router.py`、`events.py`，先用假执行打通五个接口 | 首帧含 `task.id` 和 `contextId`；两类更新事件都带 `contextId`；`status.message.messageId` 存在 |
| 5 | `adapter.py` 接 `answer_question` | 范围外变成 `need_delegate`；`StepInput` 留在适配层；现有 invoke 测试仍通过 |
| 6 | `store.py`、`service.py`、`worker.py` | 重复 `messageId` 不双开；上下文不一致返回 400；取消后结果不回写；同一 `messageId` 可重连；重启对 `SUBMITTED` 和 `WORKING` 都写入失败 Artifact |
| 7 | 测试客户端串起服务端行为 | 覆盖开发指令第六节；阻塞缺省和显式 `returnImmediately=true` 分开断言；不依赖 KingbaseES 容器 |
