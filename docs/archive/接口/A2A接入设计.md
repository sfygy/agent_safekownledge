> 原件位置沿革：docs/A2A/ 为历史路径，调整副本与初建接口说明现同置于此，原协议见[契约登记](../../契约/README.md)。

# A2A 接入设计

本文件是 [docs/A2A/A2A接入设计.md](A2A接入设计.md) 的调整副本，作为安全经验知识智能体 A2A 服务端的设计基线。口径见 [A2A接入开发指令.md](A2A接入开发指令.md)，进度见 [A2A接入执行文档.md](A2A接入执行文档.md)。

规范字段以 [A2A 1.0 稿](../../契约/大脑与智能体交互协议/（旧）大脑接入异构智能体接口标准_A2A1.0稿.md) 和 [A2A Specification 1.0.0](https://a2a-protocol.org/v1.0.0/specification/) 的 HTTP+JSON 绑定为准。现有 `/v1` 业务接口、`/brain` 页面、知识检索和 LangGraph 问答图保持原调用方向。

`app/a2a/models.py`、`errors.py`、`card.py` 已按第 1、4、5、12 节提供线格式对象。五个接口和 SSE 已挂到 `app/main.py`。默认执行调用 `adapt_worker`，由它调用现有知识问答。差别见执行文档。

## 1. 线格式

本服务只使用 A2A 1.0.0 HTTP+JSON。

| 线上字段 | 本服务 |
| --- | --- |
| Part | `{ "data": {}, "mediaType": "application/json" }` 或单独的 `text` / `raw` / `url`。四者恰好一个 |
| 角色 | `ROLE_USER`、`ROLE_AGENT` |
| 任务状态 | `TASK_STATE_SUBMITTED`、`TASK_STATE_WORKING`、`TASK_STATE_INPUT_REQUIRED`、`TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_REJECTED`、`TASK_STATE_CANCELED`。模型认识 `TASK_STATE_AUTH_REQUIRED`，本期不产生 |
| 名片地址 | `supportedInterfaces[].url`、`protocolBinding`、`protocolVersion` |
| 鉴权 | `securitySchemes.bearer.httpAuthSecurityScheme.scheme=Bearer`，`securityRequirements[].schemes` |
| 流事件 | `statusUpdate`、`artifactUpdate` 都带 `taskId` 和 `contextId` |
| 状态消息 | 服务端 Message 带 `messageId`、`contextId`、`taskId`、`role`、`parts` |

入站 Part 在合法内容字段旁边多带的未知字段忽略，响应里不出现。只有未知字段、没有 `text` / `raw` / `url` / `data` 的 Part 拒绝。`role=user`、`state=working` 这类短名拒绝。

资源路径相对于 `supportedInterfaces[0].url`：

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
| 鉴权 | 配置 `A2A_BEARER_TOKEN` 后，四个任务接口校验 Bearer。拉名片保持公开。本期不另设 403 |
| 任务编号 | 服务端生成 `task.id`。新建时客户端可以提供 `contextId`，服务端原样保存；不提供时由服务端生成 |
| `contextId` 核对 | 只带 `taskId` 时，从该任务读出 `contextId`。两者都带且不一致时返回 400 |
| 新建 | 省略 `taskId`。空字符串按省略处理 |
| 幂等 | `messageId` 是不透明字符串。重复提交返回原任务，不第二次执行 |
| 续跑 | 新的 `messageId` 加原 `task.id`，仅当任务处于 `TASK_STATE_INPUT_REQUIRED` |
| 断流后的读取 | 客户端用 `GET /tasks/{id}`。本服务不实现 SubscribeToTask |
| `returnImmediately` | 只解释 `message:send`。缺省和 `false` 等待终态或 `TASK_STATE_INPUT_REQUIRED`。显式 `true` 在 `TASK_STATE_WORKING` 后返回。流式忽略 |
| 范围外问题 | Artifact 写成 `need_delegate`，任务为 `TASK_STATE_COMPLETED` |
| 同一任务上的澄清 | 任务为 `TASK_STATE_INPUT_REQUIRED`，`data.status` 为 `need_clarify`，并关闭当前流 |
| 取消 | 可取消任务立即改为 `TASK_STATE_CANCELED`。正在执行的 `answer_question` 不能从内部打断，返回值丢弃 |
| 进程重启 | `TASK_STATE_SUBMITTED` 和 `TASK_STATE_WORKING` 先写入失败 Artifact，再标 `TASK_STATE_FAILED`。`TASK_STATE_INPUT_REQUIRED` 保持不变 |
| 进程数 | 一期只启动一个进程。多个 worker 共用同一个 SQLite 时，每个进程启动都会把其他进程正在执行的任务收成 `interrupted_by_restart` |
| 一期排除 | Push、任务列表、Extended Agent Card、SubscribeToTask、Webhook、JSON-RPC、gRPC |
| 内容类型 | 任务请求使用 `application/json` |

## 3. 模块结构

协议路由由 `app/main.py` 挂载。`app/query.py`、`app/agent_graph.py` 和 `app/agent_invoke.py` 不改调用方向。

| 文件 | 职责 | 当前 |
| --- | --- | --- |
| `app/a2a/models.py` | Agent Card、Message、Part、Task、Artifact 和流事件 | 已有。Part 四选一；短枚举名拒绝 |
| `app/a2a/errors.py` | HTTP 与 `google.rpc.Status` 错误体 | 已有。`reason` 不带 `Error` 后缀 |
| `app/a2a/card.py` | 组装名片 | 已有。未配置令牌时不写安全字段。`GET /.well-known/agent-card.json` 已挂载 |
| `app/a2a/auth.py` | 校验 Bearer，不把令牌写入日志 | 已有。未配置令牌时四个任务接口不鉴权 |
| `app/a2a/store.py` | `TaskStore` 和 `SqliteTaskStore` | 已有。WAL；每次迁移单独提交；重启后仍能读到 Artifact |
| `app/a2a/service.py` | 建任务、幂等、上下文核对、查询、取消 | 已有。默认执行器调用 `adapt_worker` |
| `app/a2a/adapter.py` | 工人 `data` 与现有问答、Artifact.data 的转换 | 已有。路由通过它调用 `answer_question`。`need_clarify` 进入 `TASK_STATE_INPUT_REQUIRED` |
| `app/a2a/worker.py` | 后台执行；调用前后检查取消 | 未实现。取消检查目前在 `service.py` |
| `app/a2a/events.py` | 编码当前这条 SSE | 已有。一帧一个 `data:` JSON |
| `app/a2a/router.py` | 五个 HTTP 入口 | 已有。挂载前缀取 `A2A_PUBLIC_URL` 的路径 |
| `app/a2a/client.py` | 一期验收用的 HTTP 客户端 | 已有。只调用五个接口，不订阅，不调用知识库 |
| `app/a2a/machine.py` | 内存中的状态迁移，供服务层复用其规则 | 已有。状态值为 `TASK_STATE_*`，澄清产物与等待输入同一次写入 |

配置在 `app/config.py`：`a2a_public_url`、`a2a_sqlite_path`、`a2a_bearer_token`、`a2a_send_wait_seconds`。默认数据库文件是 `data/a2a_tasks.sqlite`。`data/*.sqlite`、`data/*.sqlite-wal` 和 `data/*.sqlite-shm` 已加入 `.gitignore`。进程启动时打开这个库，并调用 `recover_interrupted`。

测试不依赖 KingbaseES：

| 测试文件 | 覆盖 |
| --- | --- |
| `tests/test_a2a_models.py` | 已有。Part 四选一、枚举名、名片 `supportedInterfaces`、`extendedAgentCard`、`securityRequirements.schemes` |
| `tests/test_a2a_store.py` | 已有。重启后可读到失败 Artifact；已提交 Artifact 可被新连接查询 |
| `tests/test_a2a_service.py` | 已有。第一帧发出前，另一个连接已能读到 `TASK_STATE_WORKING` |
| `tests/test_a2a_routes.py` | 已有。五个接口、SSE 首帧、断开后 GET、错误体。默认执行走适配层；协议用例可注入假执行 |
| `tests/test_a2a_client.py` | 已有。独立客户端按开发指令第六节验收。缺省阻塞和 `returnImmediately=true` 分开断言。不订阅，不依赖 KingbaseES |
| `tests/test_a2a_adapter.py` | 已有。澄清进入 `TASK_STATE_INPUT_REQUIRED` 并保存 `need_clarify` |
| `tests/test_a2a_machine.py` | 已有。澄清产物与 `TASK_STATE_INPUT_REQUIRED` 同一次迁移 |

## 4. 名片

`GET /.well-known/agent-card.json`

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
  "capabilities": {
    "streaming": true,
    "pushNotifications": false,
    "extendedAgentCard": false
  },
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

`name`、`description`、`version`、`supportedInterfaces`、`capabilities`、`defaultInputModes`、`defaultOutputModes`、`skills` 必填。每个 skill 都有 `id`、`name`、`description`、`tags`。名片不写顶层 `url`、顶层 `protocolVersion` 和业务 JSON Schema。`streaming` 固定为 `true`。

配置 Bearer 时增加：

```json
{
  "securitySchemes": {
    "bearer": {
      "httpAuthSecurityScheme": {
        "scheme": "Bearer"
      }
    }
  },
  "securityRequirements": [
    {
      "schemes": {
        "bearer": {
          "list": []
        }
      }
    }
  ]
}
```

未配置令牌时不写这两项。响应头固定 `Cache-Control: no-store`。

部署到子路径时只改 `A2A_PUBLIC_URL`，例如 `https://station.local/services/safety-kb`。挂载前缀是它的路径，五个接口仍用上表的相对路径。

进程不能提供流式能力时，名片返回 HTTP 503，已落库任务的 GET 和取消仍可用。本期不做单独的维护开关。`GET /health` 不作为 A2A 派发依据。

## 5. 协议模型

`POST /message:stream` 和 `POST /message:send` 要求 `Content-Type: application/json`。四个任务接口要求 `A2A-Version: 1.0`。`GET /tasks/{id}` 没有请求体。取消可以空体或 `{}`。拉名片不校验 `A2A-Version`。

### 5.1 Message

`/message:stream` 与 `/message:send` 共用 `message`：

| 字段 | 规则 |
| --- | --- |
| `messageId` | 必填，非空，由消息创建方提供。服务端不解析其内部结构 |
| `role` | 入站必须是 `ROLE_USER` |
| `taskId` | 缺省或空字符串表示新建。非空必须是已有 `task.id` |
| `contextId` | 新建时可选。续跑时若提供，必须与任务上的值相同 |
| `parts` | 至少一个内容字段为 `data`、且 `mediaType` 为 `application/json` 的 Part |

`configuration.returnImmediately` 只作用于 `/message:send`。缺省按 `false`。流式请求里出现该字段时忽略。

`data` 对象是场站工人输入：

| 字段 | 规则 |
| --- | --- |
| `schema` | 必填，一期接受 `lng.station.worker.input/v1` |
| `trace_id` | 可选，只记日志 |
| `actor.user_id` | 必填，非空。`role`、`org` 原样保存，不参与授权 |
| `contract` | 必填对象 |
| `step_input` | 必填对象 |

Part 必须恰好包含 `text`、`raw`、`url`、`data` 之一。`raw` 是 base64，解码后不超过 2 MiB。`url` 只保存，一期不下载。出现 `card_reply` 时返回 400。载荷里的信封 `task_id` 不作为 A2A 任务号。校验失败发生在写任务之前。

### 5.2 注册表 Schema 与 StepInput

Agent Card 不放 JSON Schema。当前没有单独的注册表文件进入本仓库。`agent_id=safety_experience_kb` 的本期入参就是现有 `StepInput`：

| 字段 | 本期规则 |
| --- | --- |
| `mode` | 必填，`answer` 或 `slice` |
| `question` | 必填，非空 |
| `question_type`、`entities`、`ontology_pack`、`prior_turn` | 可选，缺省按现有模型 |

这组字段属于适配层，不属于协议对象。`step_input` 里未列出的字段忽略。注册表以后新增字段时，先改适配层和它的测试。

出参外壳遵守 1.0.0，`data` 内部才是 `lng.station.worker.output/v1`。

### 5.3 Task、状态消息和 Artifact

任务对象包含 `id`、`contextId`、`status`、`artifacts`。`historyLength` 缺省或为 0 时不带 `history`。正数表示最多返回最近的这么多条消息，按原顺序保留尾部；负数拒绝。一期验收只覆盖缺省和 0。

`status.state` 使用第 1 节的枚举。本期知识问答会进入 `TASK_STATE_SUBMITTED`、`TASK_STATE_WORKING`、`TASK_STATE_INPUT_REQUIRED`、`TASK_STATE_COMPLETED`、`TASK_STATE_FAILED` 和 `TASK_STATE_CANCELED`。`TASK_STATE_REJECTED` 与 `TASK_STATE_AUTH_REQUIRED` 留在模型中，没有迁移进入它们。

服务端写出的 `status.message`：

| 字段 | 规则 |
| --- | --- |
| `messageId` | 服务端新生成的 UUID |
| `role` | `ROLE_AGENT` |
| `taskId`、`contextId` | 与所属任务相同 |
| `parts` | 恰好一个 `{ "text": "给现场看的短句" }` |

Artifact 外壳含 `artifactId` 和 `parts`。一期每次给出完整内容，不写 `append`、`lastChunk`。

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

`data.status` 使用 `completed`、`failed`、`need_clarify`、`need_delegate`。本服务总是写出这个字段。`options` 只从同时具备 `id` 和 `label` 的 `cards` 转换。

## 6. 状态迁移

新任务先落 `TASK_STATE_SUBMITTED` 并占用 `messageId`，随即改为 `TASK_STATE_WORKING`，然后才发送第一帧和调用问答。两步都在后台问答之前完成并提交，因此崩溃窗口里两种状态都可能留下。第一帧使用提交之后的实际状态。

| 当前状态 | 事件 | 下一状态 |
| --- | --- | --- |
| 无 | 校验通过的新消息 | `TASK_STATE_SUBMITTED`，随后 `TASK_STATE_WORKING` |
| `TASK_STATE_WORKING` | 问答完成，且业务态为 `completed` 或 `need_delegate` | `TASK_STATE_COMPLETED` |
| `TASK_STATE_WORKING` | 问答结果为 `need_clarify` | `TASK_STATE_INPUT_REQUIRED` |
| `TASK_STATE_WORKING` | 问答失败、抛错或重启回收 | `TASK_STATE_FAILED` |
| `TASK_STATE_WORKING` 或 `TASK_STATE_SUBMITTED` | 取消 | `TASK_STATE_CANCELED` |
| `TASK_STATE_INPUT_REQUIRED` | 上下文一致或省略的新消息 | `TASK_STATE_WORKING` |
| `TASK_STATE_INPUT_REQUIRED` | 取消 | `TASK_STATE_CANCELED` |
| `TASK_STATE_CANCELED` | 再次取消 | 保持不变，HTTP 200 |
| `TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_REJECTED` | 取消 | 保持不变，HTTP 400 |

进入 `TASK_STATE_INPUT_REQUIRED` 时，同一事务写入 `data.status=need_clarify` 的 Artifact。该产物的 `data.status` 不是 `completed`。

知识问答图仍然是一次无检查点调用。续跑是在同一 `task.id` 上用新的 `step_input` 再调用一次 `answer_question`，不是恢复 LangGraph 中断。

知识库失败、未知状态和缺少对象 `output` 的完成结果使用 `TASK_STATE_FAILED`。范围外问题使用完成态加 `need_delegate`。

## 7. 幂等、上下文、取消和重启

| 请求 | 处理 |
| --- | --- |
| 新 `messageId`，无 `taskId` | 新建任务 |
| 已有 `messageId` | 返回原任务的当前快照，不第二次执行 |
| 新 `messageId`，任务处于 `TASK_STATE_INPUT_REQUIRED`，上下文一致或省略 | 在原任务上继续 |
| `taskId` 与 `contextId` 不一致 | HTTP 400，任务不变 |
| `taskId` 不存在 | HTTP 404 |
| 新 `messageId`，任务仍是 `TASK_STATE_WORKING` 或 `TASK_STATE_SUBMITTED` | HTTP 400，不并行执行 |
| 新 `messageId`，任务已是终态 | HTTP 400，不重新打开 |

`messageId` 与 `task.id` 在第一帧之前提交。同一 `messageId` 的重试，无论走 `message:stream` 还是 `message:send`，都返回这张任务的已提交快照。

取消使用空对象或空体。可取消状态在拿到锁后立即写成 `TASK_STATE_CANCELED`，并写一条带 `messageId` 的状态消息。这条消息的 `role` 是 `ROLE_AGENT`，正文是「任务已取消」。已经取消时返回 HTTP 200 和原任务。其余终态返回 HTTP 400，`reason` 为 `TASK_NOT_CANCELABLE`。

`answer_question` 进入之后不能安全地中止线程或图。取消按这个顺序闭合：

1. 调用开始前发现已取消：不调用问答。
2. 调用已经开始：让这次调用返回，丢弃返回值。
3. 写 Artifact 和改状态在同一把任务锁里。锁内若已是 `TASK_STATE_CANCELED`，不写入完成或等待输入，也不把状态改回去。
4. 取消之前已经提交的 Artifact 保留。

客户端断开 SSE 不走取消，后台调用继续。执行在返回响应之前已经放到后台线程；流只推已经提交的快照、产物和终态。断开这条流不会停掉那次执行。

进程启动时扫描 `TASK_STATE_SUBMITTED` 和 `TASK_STATE_WORKING`。每个任务在同一事务中先追加 Artifact，再改为 `TASK_STATE_FAILED`：

| Artifact.data 字段 | 值 |
| --- | --- |
| `status` | `failed` |
| `output.error` | `interrupted_by_restart` |
| `speech` | 任务因服务重启中断 |
| `options` | `[]` |
| `delegate_to` | `null` |

`TASK_STATE_INPUT_REQUIRED` 和已经终态的任务不动。

## 8. 任务存储

SQLite 使用 WAL。单次状态迁移，以及“Artifact 加对应状态”，放在同一事务里。`artifactUpdate` 入队前，该事务已经提交。

`tasks` 保存 `id`、`context_id`、`state`、`status_message_json`、`agent_id`、`trace_id`、`cancel_requested`、`error_code`、`created_at`、`updated_at`。`state` 存 `TASK_STATE_*`。

`messages` 以 `message_id` 为主键，保存所属 `task_id`、`role` 和规范化后的 Message。

`artifacts` 以 `task_id + seq` 为主键，保存 `artifact_id` 和完整 Artifact。

存储层不保存 `Authorization` 和 Bearer。出现这两个字段名时拒绝写入，已开始的事务回滚。内存状态机的 `state` 使用 `TASK_STATE_*`。写入 SQLite 时沿用同一枚举名。

`SqliteTaskStore` 把每一次 `begin`、`start`、`finish`、`cancel`，以及每一个被重启回收的任务，各放在一个事务里。`finish` 提交后，Artifact 带 `artifactId` 和 `parts[].data`。另一个连接可以按 `messageId` 读到已经提交的任务。`app/main.py` 启动时调用 `recover_interrupted`。一期只部署一个进程；多个 worker 会在各自启动时回收彼此仍在执行的任务。

## 9. 流式、查询和非流式

### 9.1 正常流

成功时 HTTP 200，`Content-Type: text/event-stream`。每一帧恰好包含 `task`、`statusUpdate`、`artifactUpdate` 之一。

```text
data: {"task":{"id":"...","contextId":"...","status":{"state":"TASK_STATE_WORKING","message":{"messageId":"...","role":"ROLE_AGENT","taskId":"...","contextId":"...","parts":[{"text":"正在检索安全经验知识。"}]}},"artifacts":[]}}

data: {"artifactUpdate":{"taskId":"...","contextId":"...","artifact":{"artifactId":"...","parts":[{"data":{},"mediaType":"application/json"}]}}}

data: {"statusUpdate":{"taskId":"...","contextId":"...","status":{"state":"TASK_STATE_COMPLETED","message":{"messageId":"...","role":"ROLE_AGENT","taskId":"...","contextId":"...","parts":[{"text":"给现场看的短句"}]}}}}
```

短句同时放在 `status.message` 和 `data.speech`。引用只放 `data.output`。

终态或 `TASK_STATE_INPUT_REQUIRED` 的状态帧发送后关闭这条流。关流前可以再发一帧已经落库的 Task 快照。当前流关闭不影响已经在跑的问答，也不取消任务。问答线程在响应体开始之前已经启动。

同一任务的原始请求只有这一条活流。状态文本若在断开期间没被客户端读到，验收以已落库的 Artifact 和 `GET /tasks/{id}` 为准。

### 9.2 同一 messageId 再次到达

再次到达不启动第二次问答，也不注册订阅：

1. 任务仍在执行：返回当前已提交快照。流式响应发送当前 `task` 帧；后续新 Artifact 只由仍持有原流的那次响应继续推送。原流已经断开时，客户端改走 GET。
2. 任务已是终态或 `TASK_STATE_INPUT_REQUIRED`：流式响应发送当前快照后关闭；`message:send` 返回该 Task。

没有原 `messageId`、只有 `task.id` 时，读取入口是 `GET /tasks/{id}`。

### 9.3 `POST /message:send`

受理规则与流式相同。响应体是 `{ "task": { ... } }`。

| `returnImmediately` | 行为 |
| --- | --- |
| 缺省或 `false` | 等到 `TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_CANCELED`、`TASK_STATE_REJECTED`、`TASK_STATE_INPUT_REQUIRED` 之一，返回当时的 Task |
| `true` | 任务进入 `TASK_STATE_WORKING` 后立即返回 |

等待超过 `A2A_SEND_WAIT_SECONDS`（默认 90）仍未进入上述状态时，返回 HTTP 504，任务继续跑。调用方再查询。服务端不改写缺省值。

本服务的流式接口保持可用，不用 `UnsupportedOperationError` 表示流不可用。错误方法由 FastAPI 返回 405。1.0 稿里的降级条件是调用方规则：它只有在流式返回 400 `UnsupportedOperationError` 或 HTTP 405 时才改走 `message:send`。

### 9.4 查询

`GET /tasks/{id}` 返回 `id`、`contextId`、`status` 和 `artifacts`。最后一项 Artifact 与最后一次已提交的完整 Artifact 相同。

| 结果 | 服务端 |
| --- | --- |
| HTTP 200 | 返回当前 Task |
| HTTP 400 | 参数、版本或内容类型错误，使用第 12 节错误体 |
| HTTP 401 | 鉴权失败，先于任务查找 |
| HTTP 404 | `TASK_NOT_FOUND` |
| HTTP 5xx | 未预期故障。已提交的任务号仍然有效 |

## 10. 业务适配

适配层调用 `answer_question`，传入 `ontology_pack`。不调用现有 invoke HTTP。

| 现有结果 | Task `state` | Artifact `status` | `delegate_to` |
| --- | --- | --- | --- |
| `completed`，且 `answer_status` 不是 `out_of_scope` | `TASK_STATE_COMPLETED` | `completed` | `null` |
| `completed`，`answer_status=out_of_scope` | `TASK_STATE_COMPLETED` | `need_delegate` | `suggest_intent` |
| `need_clarify` | `TASK_STATE_INPUT_REQUIRED` | `need_clarify` | `null` |
| `failed`，含知识库不可用 | `TASK_STATE_FAILED` | `failed` | `null` |
| 其他或抛错 | `TASK_STATE_FAILED` | `failed` | `null` |

`need_clarify` 的 `output` 可以是对象；缺少对象时写成空对象，任务仍进入 `TASK_STATE_INPUT_REQUIRED`。`completed` 缺少对象形式的 `output` 时改为失败，`output.error` 为 `worker_failed`，不保留上游错误文本。

任务建立之后的知识库失败仍让原流保持 HTTP 200，`output.error` 为 `kingbase_unavailable`。现有业务接口继续按自己的契约返回 HTTP 503。

`task_outcome` 直接使用上表的 `TASK_STATE_*`。本智能体自己的 `need_clarify` 进入 `TASK_STATE_INPUT_REQUIRED`，表示同一任务还要续跑。`TASK_STATE_COMPLETED` 配 `need_clarify` 是另一组合法组合，表示原任务不再续跑；适配层不产生这组组合。

`TaskMachine.finish` 在同一次迁移写入 Artifact 并离开 `TASK_STATE_WORKING`。任务状态和产物 `status` 必须匹配：`TASK_STATE_COMPLETED` 只接受 `completed`、`need_clarify`、`need_delegate`；`TASK_STATE_FAILED` 只接受 `failed`；`TASK_STATE_INPUT_REQUIRED` 只接受 `need_clarify`。不匹配时任务保持 `TASK_STATE_WORKING`，不写产物。任务已是 `TASK_STATE_CANCELED` 时，这次写入被丢弃。

## 11. 访问范围

本服务一期是单一信任域。配置了 Bearer 时，持有该令牌的调用方可以操作本进程里的全部 A2A 任务；未配置时，本地调用方视作同一个主体。`actor.user_id` 只记日志。

检查顺序是先鉴权，再读存储。未通过鉴权返回 401，不透露任务是否存在。未知任务返回 404。不提供任务列表。按用户、岗位或场站拆分可见性不在本期，因此没有单独的 403。

## 12. 错误

错误体：

```json
{
  "error": {
    "code": 404,
    "status": "NOT_FOUND",
    "message": "The specified task ID does not exist or is not accessible",
    "details": [
      {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": "TASK_NOT_FOUND",
        "domain": "a2a-protocol.org",
        "metadata": {
          "taskId": "a2a-uuid"
        }
      }
    ]
  }
}
```

`error.code` 使用 HTTP 状态数字。`reason` 不带 `Error` 后缀。`message` 和 `metadata` 不放令牌。

| 条件 | HTTP | `status` | `reason` | 1.0 稿中的错误 |
| --- | --- | --- | --- | --- |
| `A2A-Version` 缺失或不是 `1.0` | 400 | `FAILED_PRECONDITION` | `VERSION_NOT_SUPPORTED` | `VersionNotSupportedError` |
| 内容类型不受支持 | 400 | `INVALID_ARGUMENT` | `CONTENT_TYPE_NOT_SUPPORTED` | `ContentTypeNotSupportedError` |
| JSON、枚举、Part、上下文字段或 `card_reply` 不合法 | 400 | `INVALID_ARGUMENT` | `INVALID_ARGUMENT` | 稿未单列名称 |
| 终态上发送新消息，或执行中并行发送另一条消息 | 400 | `FAILED_PRECONDITION` | `UNSUPPORTED_OPERATION` | `UnsupportedOperationError` |
| 取消已完成、失败或拒绝的任务 | 400 | `FAILED_PRECONDITION` | `TASK_NOT_CANCELABLE` | `TaskNotCancelableError` |
| Bearer 失败 | 401 | `UNAUTHENTICATED` | `UNAUTHENTICATED` | 认证失败 |
| 任务不存在 | 404 | `NOT_FOUND` | `TASK_NOT_FOUND` | `TaskNotFoundError` |
| 阻塞式 `message:send` 等待超时 | 504 | `DEADLINE_EXCEEDED` | `DEADLINE_EXCEEDED` | 稿未单列；任务继续 |
| 存储或未预期异常 | 500 | `INTERNAL` | `INTERNAL` | 临时故障 |

`InvalidAgentResponseError` 由调用方在判定对端响应不合法时使用。本服务不返回这个 `reason`。

重复取消已取消任务返回 HTTP 200 和原任务。未注册的排除接口不实现。

## 13. 日志

每条任务日志包含 `agent_id`、`messageId`、`task.id`、`trace_id`、迁移后的 `state` 和 `reason`。不记录 `Authorization`、Bearer、模型 API Key 和数据库口令。

## 14. 调用方边界

下列事项由大脑实现。本服务不读取注册表里的租约，不熔断自己，不调用接口 B：

- 信封 `task_id` 与 `remote.handle` 写在同一次检查点里，并且发生在它第一次建任务之前。
- 点卡在接口 C 翻译成新的 Message，再带原 `task.id` 调用 `message:stream`。
- 有句柄且不是点卡时只 GET。出站补查一期默认关闭。
- 连续任务失败、401 / 403 打标和重新拉名片。
- 节点 7 按注册表 Schema 验收 `output`，并把 `TASK_STATE_INPUT_REQUIRED`、`need_delegate` 译成卡片或再派发。
- 流式每一帧都不调用接口 B。整段 `speech` 随任务状态一次交付。

做不到在调用方租约内给出终态或 `TASK_STATE_INPUT_REQUIRED` 的能力，按 1.0 稿不登记为应急工人。那是登记条件，不是本服务的计时器。

## 15. 后续实现

适配层已经接到五个接口，独立客户端已按开发指令第六节验收。完成标准如下。

| 顺序 | 内容 | 完成标准 |
| --- | --- | --- |
| 1 | `models.py`、`errors.py`、`card.py`（已完成） | 名片含 `supportedInterfaces`、`extendedAgentCard=false` 和 skill `description`；配置 Bearer 时 `securityRequirements` 含 `schemes`；Part 与枚举按第 1 节校验 |
| 2 | `router.py`、`events.py`，先用假执行打通五个接口（已完成） | 首帧含 `id` 和 `contextId`；更新事件带 `taskId` 与 `contextId`；`status.message.messageId` 存在；终态和 `INPUT_REQUIRED` 后关流 |
| 3 | 适配层与状态机对齐 1.0（已完成） | `need_clarify` 进入 `TASK_STATE_INPUT_REQUIRED` 并带上产物；`need_delegate` 仍是完成态；现有 invoke 测试仍通过 |
| 4 | `store.py`、`service.py`（已完成）；`worker.py` 未实现 | 重复 `messageId` 不双开；提交后可按该 `messageId` 查到任务；Artifact 与状态同一次提交；取消后结果不回写；重启回收 `SUBMITTED` 和 `WORKING` 并留下失败 Artifact。默认执行调用 `adapt_worker` |
| 5 | 测试客户端（已完成） | 覆盖开发指令第六节。阻塞缺省和显式 `returnImmediately=true` 分开断言。断开后用 GET 取同一 Artifact。不实现订阅，不依赖 KingbaseES 容器 |

独立客户端已对照开发指令第六节验收线格式、澄清状态、断流查询和错误体。未注册的订阅路径不会返回任务流。
