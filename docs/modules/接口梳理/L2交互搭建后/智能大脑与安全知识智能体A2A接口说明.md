# 智能大脑与安全知识智能体 A2A 基线接口说明

> **文档性质**：本文是本地 A2A 实现的当前行为记录，不是新版 A2A 协议的规范契约。新版协议、交互形态与验收以[《大脑接入异构智能体接口标准 · A2A 1.0 稿》](../../../architecture/大脑与智能体交互协议/（新）大脑接入异构智能体接口标准_A2A1.0稿.md)和[《大脑接入异构智能体交互规范》](../../../architecture/大脑与智能体交互协议/大脑接入异构智能体交互规范.md)为准；新旧差异、一期范围和迁移状态见[《新版 A2A 协议迁移差异与一期实施方案》](./新版A2A协议迁移差异与一期实施方案.md)。

本说明面向智能大脑的接入开发和联调人员。智能大脑通过 **A2A 1.0 HTTP+JSON** 调用技能 `safety_experience_kb`，获取安全知识答复及现行原文引用，或根据返回结果向用户澄清、转交其他能力。服务版本为 `0.1.0`，接口基于 `main@79784a1` 的当前工作树实现及已有验收记录。真实智能大脑在目标环境的端到端联调尚待验收。

## 文档范围

本文记录本地 A2A 实现在所引实现基线（`main@79784a1`）上观察到、并已有验收记录的行为，供当前开发和联调参考。它不代表本地实现已经符合新版 A2A 协议，也不是未来接入的规范契约；新版协议下的接口、交互形态和验收以新版接口标准与交互规范为准，新旧口径的差异、一期实施范围和迁移状态见迁移方案。文中 `lng.station.worker.*` schema、确认与澄清报文、L1/L2 产物等均按本地当前行为描述，迁移完成后以新版 `lng.station.channel.*` 口径为准。

## 角色和调用时序

| 参与方 | 职责 |
| --- | --- |
| 现场用户 | 提出安全知识问题，在澄清时补充设备类型、位号或其他必要信息。 |
| 智能大脑 | 判断意图和风险，选择技能，整理完整问句和已识别对象。按接入方案，节点 6 负责委派和保存远端任务句柄，节点 7 消费结果。用户补充信息和越界分流都由大脑接续。 |
| 安全经验知识智能体 | 接收委派并管理任务，判断知识问答、缺少对象或范围外，检索和核验依据后返回相应结果。应急处置和实时数据查询由大脑调度对应能力。 |

`Worker` 指大脑委派的专业执行方，本文中是安全经验知识智能体。`Task` 是服务端维护的任务记录，含任务状态和累计产物。`Context ID` 用于关联上下文。`Artifact` 是随任务保存的一条结构化产物，例如计划、进度或业务结果。SSE（Server-Sent Events）是在一次 HTTP 响应中持续返回任务事件的方式。

```mermaid
sequenceDiagram
    participant U as 现场用户
    participant B as 智能大脑
    participant K as 安全经验知识智能体
    U->>B: 提问
    B->>K: 读取 Agent Card，选择技能
    alt 实时展示
        B->>K: POST /message:stream
        K-->>B: 任务快照、产物更新、本轮状态
    else 按调度轮询
        B->>K: POST /message:send，立即返回
        K-->>B: 任务快照
        B->>K: GET /tasks/{task_id}，按调度续取
        K-->>B: 当前状态及累计产物
    end
    alt 等待澄清
        B-->>U: 展示澄清问题和选项
        U->>B: 补充设备信息
        B->>K: 原任务主键和上下文、新消息
    else 本轮结束
        Note over B: 结合任务状态和业务结果处理回答、缺依据、分流或故障
    end
```

有调度器的大脑可在首次受理后将 `task.id`、`task.contextId` 和请求的 `messageId` 保存到检查点，后续调度周期调用 Get。需要在界面上持续展示进展时使用 SSE，断开后仍可用同一 Task 查询。

## 接入准备和 Agent Card

1. 从大脑实际运行环境确认服务网络可达。部署方提供可达的 HTTPS 基址（含部署路径前缀）和测试凭据。本文的 `http://127.0.0.1:8000` 只用于同一台机器上的示例。
2. 按大脑接入方案以 `runtime: a2a` 注册技能，填写 `endpoint.card_url`，启用鉴权时填写密钥引用 `endpoint.auth_ref`。意图可按 `knowledge_qa` 对接，实际场景、对象和动作白名单、风险上限及权限由大脑侧核准。
3. 读取 Agent Card（能力名片），核对 `skills[].id` 和 `supportedInterfaces[]` 中的协议绑定、版本和 URL。以名片里的 URL 为五个 A2A 路由的基址，拼接时保留部署前缀。例如基址是 `https://safety-kb.example.com/kb-a2a`，名片地址就是 `https://safety-kb.example.com/kb-a2a/.well-known/agent-card.json`。

| 方法和相对基址的路径 | 用途 | 成功响应 |
| --- | --- | --- |
| `GET /.well-known/agent-card.json` | 发现接口和技能 | Agent Card JSON |
| `POST /message:send` | 下发后等待本轮结束，或立即获取任务句柄 | JSON，顶层为 `task` |
| `POST /message:stream` | 下发并实时接收任务事件 | `text/event-stream` |
| `GET /tasks/{task_id}` | 查询状态及累计产物 | JSON，顶层直接为 Task |
| `POST /tasks/{task_id}:cancel` | 取消任务 | JSON，顶层直接为 Task |

下列 HTTP 请求可复制到支持 `.http` 变量的客户端。把变量放在请求文件顶部或在各请求中直接替换。各任务 ID 填实际响应中的值，首次投递或提交新的澄清信息时生成新的 `messageId`。示例中的账号、任务 ID、域名及条款正文用于展示报文格式。

```http
@baseUrl = http://127.0.0.1:8000
@bearerToken = REPLACE_WITH_TEST_TOKEN
@taskId = REPLACE_WITH_SEND_TASK_ID
@cancelTaskId = REPLACE_WITH_CANCEL_TASK_ID
@clarifyTaskId = REPLACE_WITH_CLARIFY_TASK_ID
@clarifyContextId = REPLACE_WITH_CLARIFY_CONTEXT_ID
```

```http
GET {{baseUrl}}/.well-known/agent-card.json HTTP/1.1
```

名片公开读取，返回 HTTP 200 和 `Cache-Control: no-store`。下面是启用 Bearer 时的名片。服务版本 `version` 和协议版本 `supportedInterfaces[].protocolVersion` 分别用于识别服务版本与选择协议。

```json
{
  "name": "安全经验知识库",
  "description": "检索安全经验知识，核对证据并回答知识问题",
  "version": "0.1.0",
  "supportedInterfaces": [
    {"url": "http://127.0.0.1:8000", "protocolBinding": "HTTP+JSON", "protocolVersion": "1.0"}
  ],
  "capabilities": {"streaming": true, "pushNotifications": false, "extendedAgentCard": false},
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
  ],
  "securitySchemes": {"bearer": {"httpAuthSecurityScheme": {"scheme": "Bearer"}}},
  "securityRequirements": [{"schemes": {"bearer": {"list": []}}}]
}
```

## 鉴权和请求头

- Send、Stream、Get、Cancel 都带 `A2A-Version: 1.0`。Send、Stream 发送 JSON，请带 `Content-Type: application/json`，可加 `charset=utf-8`。Cancel 带非空请求体时也用此媒体类型，正文为 JSON 对象。
- 配置 `A2A_BEARER_TOKEN` 后，四个任务接口都要带 `Authorization: Bearer <token>`，使用部署方通过密钥渠道提供的值。令牌缺失或不匹配时返回 HTTP 401。名片只发布认证方案，密钥值由两端分别注入。
- 当测试服务的 `A2A_BEARER_TOKEN` 为空时，名片省略安全声明，四个任务请求可去掉 `Authorization`。该设置仅适用于双方约定的无鉴权测试环境。名片自身无需版本头或 Bearer。

## 下发安全知识任务

Send 和 Stream 使用同一份业务请求结构。`message.role` 固定是 `ROLE_USER`，`message.parts` 中放一个 `mediaType=application/json` 的 `data` Part，业务对象写在 `data` 内。服务取第一个符合媒体类型的 data Part。首轮可省略 `taskId` 和 `contextId`，服务分配两者。若首轮传入非空 `contextId`，服务沿用该值。

### POST /message:send

下例以 `configuration.returnImmediately: true` 受理后立即返回。大脑保存 `task.id` 和 `task.contextId`，按调度查询 `task.id`。

```http
POST {{baseUrl}}/message:send HTTP/1.1
A2A-Version: 1.0
Authorization: Bearer {{bearerToken}}
Content-Type: application/json; charset=utf-8
Accept: application/json

{
  "message": {
    "messageId": "msg-demo-send-001",
    "role": "ROLE_USER",
    "parts": [
      {
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "trace-demo-001",
          "actor": {"user_id": "operator-demo"},
          "contract": {"intent": "knowledge_qa"},
          "step_input": {"mode": "answer", "question": "什么是突发性泄漏？"}
        }
      }
    ]
  },
  "configuration": {"returnImmediately": true}
}
```

HTTP 200 的受理响应示例。

```json
{
  "task": {
    "id": "10000000-0000-4000-8000-000000000001",
    "contextId": "20000000-0000-4000-8000-000000000001",
    "status": {
      "state": "TASK_STATE_WORKING",
      "message": {
        "messageId": "30000000-0000-4000-8000-000000000001",
        "role": "ROLE_AGENT",
        "taskId": "10000000-0000-4000-8000-000000000001",
        "contextId": "20000000-0000-4000-8000-000000000001",
        "parts": [{"text": "正在检索安全经验知识。"}]
      }
    },
    "artifacts": []
  }
}
```

省略 `configuration.returnImmediately` 或设为 `false` 时，Send 等到本轮执行结束或进入 `TASK_STATE_INPUT_REQUIRED`，仍以 `task` 包装状态和累计产物。等待上限由 `A2A_SEND_WAIT_SECONDS` 控制，默认 90 秒。超时返回 HTTP 504，后台任务继续运行。

### POST /message:stream

下例的问句需要澄清设备。Stream 固定返回 SSE，`returnImmediately` 只供 Send 使用。

```http
POST {{baseUrl}}/message:stream HTTP/1.1
A2A-Version: 1.0
Authorization: Bearer {{bearerToken}}
Content-Type: application/json; charset=utf-8
Accept: text/event-stream

{
  "message": {
    "messageId": "msg-demo-stream-001",
    "role": "ROLE_USER",
    "parts": [
      {
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "trace-demo-002",
          "actor": {"user_id": "operator-demo"},
          "contract": {"intent": "knowledge_qa"},
          "step_input": {"mode": "answer", "question": "那台泵检修要注意什么？"}
        }
      }
    ]
  }
}
```

响应为 HTTP 200，`Content-Type: text/event-stream; charset=utf-8`。每帧是 `data: ` 加一行 JSON，再加一个空行。下面保留首帧、澄清产物和本轮结束帧，省略该轮的规则路径和进度帧。

```text
data: {"task":{"id":"10000000-0000-4000-8000-000000000002","contextId":"20000000-0000-4000-8000-000000000002","status":{"state":"TASK_STATE_WORKING","message":{"messageId":"30000000-0000-4000-8000-000000000002","role":"ROLE_AGENT","taskId":"10000000-0000-4000-8000-000000000002","contextId":"20000000-0000-4000-8000-000000000002","parts":[{"text":"正在检索安全经验知识。"}]}},"artifacts":[]}}

data: {"artifactUpdate":{"taskId":"10000000-0000-4000-8000-000000000002","contextId":"20000000-0000-4000-8000-000000000002","artifact":{"artifactId":"40000000-0000-4000-8000-000000000002","parts":[{"mediaType":"application/json","data":{"schema":"lng.station.worker.output/v1","status":"need_clarify","output":{"answer_status":"need_clarify","question_type":"条款规定类","paths_used":[],"citations":[],"conflicts":[],"suggest_intent":null},"progress":{"link":"clarify","milestone":"识别缺失信息","percent":100},"speech":"无法确定所指的泵，请补充位号或设备类型。","options":[{"id":"equipment-type:pump","label":"泵"}],"delegate_to":null}}]}}}

data: {"statusUpdate":{"taskId":"10000000-0000-4000-8000-000000000002","contextId":"20000000-0000-4000-8000-000000000002","status":{"state":"TASK_STATE_INPUT_REQUIRED","message":{"messageId":"30000000-0000-4000-8000-000000000003","role":"ROLE_AGENT","taskId":"10000000-0000-4000-8000-000000000002","contextId":"20000000-0000-4000-8000-000000000002","parts":[{"text":"无法确定所指的泵，请补充位号或设备类型。"}]}}}}

```

新执行轮次的首帧是 `task` 快照，通常为 `TASK_STATE_WORKING`。中间产物和工人结果随 `artifactUpdate` 逐条到达，使用事件的 `taskId`、`contextId` 将它们归到任务。正常收束时 `statusUpdate` 是最后一帧，`INPUT_REQUIRED` 也会结束当轮流。每帧只有一个顶层事件字段，帧数取决于实际路径。相同消息重放的流只发一帧 Task 快照。

## 消费 Task 和 Artifact

先读 Task 的 `status.state`，再读取本轮最后一条工人结果中的 `status` 和 `output.answer_status`。HTTP 200 表示接口调用成功，问答的业务结果在上述字段中。

| `status.state` | 工人结果 | 大脑侧处理 |
| --- | --- | --- |
| `TASK_STATE_SUBMITTED` / `TASK_STATE_WORKING` | 已受理或执行中 | 保存任务句柄，继续读流或查询。新任务的首份受理快照通常已是 `WORKING`。 |
| `TASK_STATE_COMPLETED` | `completed`，`answered` | 展示 `speech` 和可定位的引用。 |
| `TASK_STATE_COMPLETED` | `completed`，`conflict` | 展示冲突说明、`output.conflicts` 和引用。 |
| `TASK_STATE_COMPLETED` | `completed`，`not_found` | 告知缺少足够的现行依据。 |
| `TASK_STATE_COMPLETED` | `need_delegate`，`out_of_scope` | 按 `delegate_to` 交回大脑路由，当前值为 `emergency` 或 `realtime_query`。 |
| `TASK_STATE_INPUT_REQUIRED` | `need_clarify`，`need_clarify` | 展示 `speech` 和 `options`，保存原任务并等待用户补充。 |
| `TASK_STATE_FAILED` | `failed`，读取 `output.error` | 按失败处理，例如 `kingbase_unavailable`、`worker_failed` 或 `interrupted_by_restart`。 |
| `TASK_STATE_CANCELED` / `TASK_STATE_REJECTED` | 已经结束，可能没有新工人结果 | 按取消或拒绝处理。 |

消费端从 `artifact.parts[]` 的 JSON data Part 取产物正文。每条 `artifactUpdate` 带完整 Artifact。按 `taskId` 归属、按 `artifactId` 合并去重，并保留服务给出的顺序。Send 和 Get 的 `artifacts[]` 是同一类产物的累计快照。`status.message.parts[0].text` 可作状态提示，结构化业务字段从工人结果读取。

| 产物 | 判别字段（相对于 `data`） | 展示与使用 |
| --- | --- | --- |
| L2 计划 | `schema=lng.station.worker.output/v1`、`status=task_path`、`output.kind=task_plan`、`output.schema=lng.local.task_plan/v1` | 读取 `output.plan_id`、`plan_source`、可选的 `fallback_reason`、`steps[].step_id` 和 `depends_on`。首份计划如有，会先于规则路径。之后可能发布重试的计划或补充计划。证据不足后的补充次数记录在 `output.constraints.replan_count`。 |
| L1 规则路径 | `schema=lng.local.task_path/v0` | 用 `route`、`compound`、`steps[].id` 和 `name` 建立本轮流程视图。L2 知识问答同样会发布规则路径。计划中的 `relation` 指关系库，进度与问答中的 `keyword` 指关系库关键词检索。 |
| 执行进度 | `schema=lng.local.task_progress/v0` | 以 `step_id` 匹配规则路径的 `steps[].id`，读取 `state`、`progress.milestone`、`progress.percent`。检索可能携带 `parallel.branches`。 |
| 工人结果 | `schema=lng.station.worker.output/v1` 且 `status` 为 `completed`、`need_clarify`、`need_delegate` 或 `failed` | 结合 Task 状态读取 `speech`、`output`、`options` 和 `delegate_to`。知识答案的结构化引用位于 `output.citations`。 |

同一轮的过程进度帧单调更新，最高 99%。正常结束、澄清或分流时，工人结果的 `progress.percent` 为 100，含义是本轮处理结束。失败可能带末次进度或 0，最终状态以 Task 为准。计划信封的进度只随该计划展示，任务进度用专门的进度帧和本轮结果更新。

`output.citations` 最多 5 条。知识叶子是可定位到条款、案例等原文的知识单元。每条引用用 `leaf_id` 标识叶子，用 `doc_name`、`title_name` 和 `locator` 展示出处，`quote` 为原文，`level` 为文件层级。向量库和本体路径提供候选叶子，引用须回查关系库的现行原文。联调可通过服务的业务 REST `GET /v1/kb/leaves/{leaf_id}` 核对 `valid`、定位和 `text`，其中 `text` 对应 `quote`。

## 查询和取消

### GET /tasks/{task_id}

使用受理任务返回的 `task.id`，该接口只读任务状态与累计产物。可选查询参数 `historyLength` 接受非负整数，当前服务的任务快照不提供 `history` 消息列表。恢复展示用 `artifacts`。

```http
GET {{baseUrl}}/tasks/{{taskId}} HTTP/1.1
A2A-Version: 1.0
Authorization: Bearer {{bearerToken}}
```

已回答时返回 HTTP 200，顶层直接是 Task。以下保留业务结果产物这一项，实际任务还会累计该轮的中间产物。引用内容为演示数据。

```json
{
  "id": "10000000-0000-4000-8000-000000000001",
  "contextId": "20000000-0000-4000-8000-000000000001",
  "status": {
    "state": "TASK_STATE_COMPLETED",
    "message": {
      "messageId": "30000000-0000-4000-8000-000000000004",
      "role": "ROLE_AGENT",
      "taskId": "10000000-0000-4000-8000-000000000001",
      "contextId": "20000000-0000-4000-8000-000000000001",
      "parts": [{"text": "定义与出处见示例资料第一条。"}]
    }
  },
  "artifacts": [
    {
      "artifactId": "40000000-0000-4000-8000-000000000001",
      "parts": [
        {
          "mediaType": "application/json",
          "data": {
            "schema": "lng.station.worker.output/v1",
            "status": "completed",
            "output": {
              "answer_status": "answered",
              "question_type": "概念原理类",
              "paths_used": ["keyword", "vector"],
              "citations": [
                {
                  "leaf_id": "leaf-demo-001",
                  "doc_name": "示例安全知识资料",
                  "title_name": "术语与定义",
                  "locator": "第一条",
                  "quote": "示例条款中的定义正文。",
                  "level": "集团级"
                }
              ],
              "conflicts": [],
              "suggest_intent": null
            },
            "progress": {"link": "answer", "milestone": "答案生成", "percent": 100},
            "speech": "定义与出处见示例资料第一条。",
            "options": [],
            "delegate_to": null
          }
        }
      ]
    }
  ]
}
```

### POST /tasks/{task_id}:cancel

用处于 `SUBMITTED`、`WORKING` 或 `INPUT_REQUIRED` 的测试任务演练，下面发送空体，也可带 JSON 对象 `{}`。如需验证澄清续跑，应选另一任务进行取消。

```http
POST {{baseUrl}}/tasks/{{cancelTaskId}}:cancel HTTP/1.1
A2A-Version: 1.0
Authorization: Bearer {{bearerToken}}
```

成功返回 HTTP 200 和直接的 Task 对象，`status.state=TASK_STATE_CANCELED`。Get 和重复 Cancel 都可读到这一状态。服务保留此前已保存的产物，并丢弃取消后迟到的结果。已发出的依赖调用可能自然返回。对已完成、失败或拒绝的任务取消会返回 `400/TASK_NOT_CANCELABLE`。

## 设备澄清和原任务续跑

当问句指向无法确定的设备时，服务先返回澄清，等信息足够后再检索。

1. 收到 `TASK_STATE_INPUT_REQUIRED` 后，按工人结果的 `speech` 提示用户，按 `options[].id`、`label` 展示可选项。例如 `equipment-type:pump` 标识「泵」这一设备类型。定位到具体设备时，大脑把解析出来的实例 ID 放入 `step_input.entities.object_ids`。
2. 根据补充的信息重写完整问句，例如把「那台泵检修要注意什么？」补为「机泵检修要注意什么？」。大脑侧把平台的 `card_reply` 转成普通 Worker 输入。A2A 入口会对含 `card_reply` 键的请求返回 `400/INVALID_ARGUMENT`。
3. 用原 `taskId` 和 `contextId`、新的 `messageId`、完整的 data Part 下发。服务只有在原任务处于 `TASK_STATE_INPUT_REQUIRED` 时才接受新的续跑消息。传入非空 `contextId` 时，必须与原上下文一致。

下例沿用 Stream，请将两个澄清变量替换成第一轮 Task 返回的 `id` 和 `contextId`。此轮只补全设备类型，若已获得实例 ID，可用实际 ID 数组填入 `object_ids`。也可改用 Send 携带同一结构。

```http
POST {{baseUrl}}/message:stream HTTP/1.1
A2A-Version: 1.0
Authorization: Bearer {{bearerToken}}
Content-Type: application/json; charset=utf-8
Accept: text/event-stream

{
  "message": {
    "messageId": "msg-demo-resume-001",
    "role": "ROLE_USER",
    "taskId": "{{clarifyTaskId}}",
    "contextId": "{{clarifyContextId}}",
    "parts": [
      {
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "trace-demo-002",
          "actor": {"user_id": "operator-demo"},
          "contract": {"intent": "knowledge_qa"},
          "step_input": {
            "mode": "answer",
            "question": "机泵检修要注意什么？",
            "entities": {"object_ids": []}
          }
        }
      }
    ]
  }
}
```

原 Task 会回到 `TASK_STATE_WORKING`。首帧带此前累计产物，随后追加本轮产物。收到新轮次的状态后更新当前展示，已处理的 `artifactId` 按历史产物保留。补充后仍缺少必要信息时，任务可以再次进入 `TASK_STATE_INPUT_REQUIRED`。

## L2 先行、重试和降级

知识问答在默认配置下先走 L2。L2 根据问句生成并校验计划，由执行器按步骤和依赖检索。L1 是既有的规则问答链路，也会为界面提供规则路径和进度视图。

- `L2_PLANNER_ATTEMPTS` 默认 `2`，表示本轮 L2 的首次尝试加一次可重试失败后的再试。规划器调用异常、空输出、非法 JSON、计划校验失败和执行器的可重试故障共用这份预算。
- **规划失败耗尽预算**时，服务先生成 `plan_source=rule_fallback` 的规则计划，并在 L2 执行已开启时按这份计划继续。缺模型配置的本机示例走这一分支。目标环境的真实模型计划以 `plan_source=llm` 识别。
- **L2 执行可重试故障**会先用剩余预算再走 L2，仍失败才由 L1 接管。不可恢复的执行故障可直接回到 L1。规则计划无法构建或有效计划发布失败时，也使用既有 L1 链路。客户端以最终 Task 和本轮工人结果为准，重试过程可产生中间产物，只收束为一份最终工人结果。
- 澄清、范围外分流和主动取消不触发上述重试或降级。`L2_REPLAN_BUDGET` 用于在证据不足、且存在可补充路径时追加计划，与失败重试预算独立。

## 幂等、超时和异常

- 同一条有效请求因网络中断或超时重发时，保留整个 `message`，包括原 `messageId`。幂等键在任务存储中唯一，服务按该 ID 返回原 Task 的当前快照，无需再次执行。调用方为每次新任务或澄清续跑生成全局唯一的消息 ID。
- 收到 Send 超时或丢失响应，已有 Task ID 就用 Get。尚未得知 ID 时，可原样重发 `message`，只将 Send 的外层等待配置设为 `returnImmediately: true`，取回句柄后 Get。SSE 断流后同样用 Get 补齐状态和产物，必要时可重放获取原 Task 的首帧快照。需要取消时调用 Cancel。
- `status.message.messageId` 由智能体生成，组装快照时可能变化。投递去重用请求的 `messageId`，快照和产物合并用 `task.id`、`contextId` 及 `artifactId`。

A2A 任务接口的协议错误为 `google.rpc.Status` 结构。读取 `error.code`、`error.status`、`error.message` 和 `error.details[0].reason`。部分任务错误还带 `metadata.taskId`。

| HTTP | `reason` | 排查或恢复 |
| --- | --- | --- |
| 400 | `VERSION_NOT_SUPPORTED` | 四个任务请求都要使用 `A2A-Version: 1.0`。 |
| 400 | `CONTENT_TYPE_NOT_SUPPORTED` | 检查 JSON 请求的 `Content-Type`。 |
| 400 | `INVALID_ARGUMENT` | 检查 JSON、消息角色、业务字段、`card_reply`、续跑上下文或 `historyLength`。 |
| 400 | `UNSUPPORTED_OPERATION` | 当前任务仍在执行或已终结，不能在原任务上绑定这条新消息。先查询 Task。 |
| 400 | `TASK_NOT_CANCELABLE` | 当前状态不允许取消，调用 Get 确认最终状态。 |
| 401 | `UNAUTHENTICATED` | 核对部署密钥和 `Authorization` 请求头。 |
| 404 | `TASK_NOT_FOUND` | 检查任务 ID、服务地址及任务数据是否持久化。 |
| 504 | `DEADLINE_EXCEEDED` | 阻塞 Send 等待超时。取回原任务并继续查询。 |
| 500 | `INTERNAL` | 服务级异常。携带 `trace_id`、请求的 `messageId` 和已有 Task ID 排查，重发沿用幂等键。 |

缺少正确版本头时，服务会先返回版本错误。以下是缺版本头的错误体示例。

```json
{
  "error": {
    "code": 400,
    "status": "FAILED_PRECONDITION",
    "message": "A2A-Version must be 1.0",
    "details": [
      {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": "VERSION_NOT_SUPPORTED",
        "domain": "a2a-protocol.org"
      }
    ]
  }
}
```

任务已受理后发生的问答失败，通过 `TASK_STATE_FAILED` 和失败产物传达。失败、取消或暂时断流时，当前 Task 快照是恢复展示的依据。

## 服务配置边界

| 配置 | 对接约定 |
| --- | --- |
| `A2A_PUBLIC_URL` | 用于发布名片 URL 并挂载同一路径前缀。仓库默认使用本机环回地址，现有容器编排的主机端口也绑定环回。目标部署配置大脑可达的 HTTPS 地址，核对网关路径和 SSE 连续送达。 |
| `A2A_BEARER_TOKEN` | 服务侧设置共享令牌，大脑从密钥引用取值。令牌作用于 A2A 四个任务接口。业务 REST、工作台及探活路由的访问控制由部署侧单独安排。 |
| `A2A_SQLITE_PATH` | 默认是应用目录下的 `data/a2a_tasks.sqlite`，保存 Task、消息和产物。目标部署要为它配置持久化目录。当前服务按单进程运行；重启恢复时，持久库中的 `SUBMITTED`、`WORKING` 会标记为失败，`INPUT_REQUIRED` 保留以供续跑。 |
| `A2A_SEND_WAIT_SECONDS` | 阻塞 Send 的等待上限，默认 90 秒。大脑侧客户端与网关的超时独立设置；按调度查询时可以立即返回。 |
| `L2_PLANNER_ENABLED`、`L2_EXECUTOR_ENABLED` | 部署默认均开启。关闭规划后走 L1。只关闭执行时仍可发布计划，执行由 L1 完成。 |
| `L2_PLANNER_ATTEMPTS`、`L2_REPLAN_BUDGET` | 分别控制 L2 失败尝试总次数和证据不足时的补充计划额度，默认分别为 2 和 1。 |
| 模型与知识依赖 | 规划模型由 `L2_PLANNER_PROVIDER`、`L2_PLANNER_MODEL` 和服务端的模型地址与密钥配置，知识检索依赖 KingbaseES、Milvus 和向量模型。调用方继续发送相同的 Worker 输入。当前默认本体适配器为 `empty`，现场对象解析由大脑提供。 |

`GET /health` 用于检查 HTTP 进程。`GET /ready` 主要反映模型配置及依赖配置存在情况，实际知识库连通和引用回查应通过知识请求验证。`GET /a2a` 是本机调试工作台。上述路径及叶子回查属于服务根路径的业务或调试入口，目标网关按实际部署暴露。

## 字段速查

| 字段 | 含义和要求 |
| --- | --- |
| 请求 `message.messageId`、`message.role` | 非空消息 ID 和固定值 `ROLE_USER`。重发保持原 ID，续跑使用新 ID。 |
| 请求 `message.taskId`、`message.contextId` | 首次可省略。续跑沿用原返回的两个 ID，`taskId` 对应快照顶层的 `id`。 |
| 请求 `message.parts[].mediaType`、`data.schema` | `application/json`、`lng.station.worker.input/v1`，大小写和版本按示例。 |
| 请求 `data.actor.user_id`、`data.contract`、`data.trace_id` | 必填非空用户标识、必填对象、可选追踪字符串。可在 `contract.intent` 写 `knowledge_qa`，服务根据实际问句判断范围。 |
| 请求 `data.step_input.mode`、`question` | 必填。模式为 `answer` 或 `slice`，均使用大脑准备好的非空完整问句执行一次知识问答。 |
| 请求 `data.step_input.entities.object_ids` | 字符串数组，可省略或留空。已定位实例时填真实实例标识；设备类型选项用于补写问句。 |
| 请求 `data.step_input.question_type`、`entities.work_type`、`prior_turn`、`ontology_pack` | 可选。服务按问句重新分类；作业类型和前轮语境应写入完整问句，当前适配器不向问答传递 `work_type` 与 `prior_turn`。本体包支持 `posts`、`equipment`、`leaf_ids`。 |
| 请求 `configuration.returnImmediately` | Send 的布尔项，`true` 立即返回，省略或 `false` 等待本轮收束。 |
| Task `id`、`contextId`、`status.state`、`artifacts` | 远端任务与上下文句柄、当前状态、累计产物。SSE 更新事件的句柄字段为 `taskId` 和 `contextId`。 |
| Artifact `artifactId`、`parts[].data` | 合并去重所用的产物 ID 与类型化业务正文。 |
| 工人结果 `speech`、`output.answer_status`、`output.citations` | 展示文本、答复结论状态、现行依据。可选的 `output.conclusion` 提供单独摘要，复合问句可带 `output.sub_questions`。 |
| 工人结果 `options`、`delegate_to`、`output.error` | 分别用于澄清、范围外分流和执行失败。 |

## 联调验收边界和待确认项

本机工作台和 HTTP 探针已有名片、鉴权、任务下发及恢复、澄清续跑、分流、取消和引用回查的记录。无模型配置的本机演练验证了 `rule_fallback` 规则计划。重试和降级的故障分支另有替身执行的验收记录。

在真实大脑目标环境中，以下项目尚待验收。

- 大脑注册表启用 `safety_experience_kb`，从节点 6 实际访问 HTTPS 名片和任务入口，验证令牌、调度查询、断流恢复、超时重放及取消回传。早期设计示例中的 `runtime: hiagent_api` 待设计与大脑侧更新，当前联调配置按 `runtime: a2a`。
- 大脑侧实现并核验 `card_reply` 转完整续跑报文及实例 ID 解析，验证同一 Task 的输入等待、恢复执行和历史产物合并。
- 节点 7 核对计划、路径、进度、业务结果和分流的实际映射。启用目标模型后观察 `plan_source=llm`，再核验执行轨迹、最终结果和现行引用。计划的发布只证明该计划可供消费，执行配置及实际检索另行验收。

## 核对来源

- 业务角色、SSE 与工作台流程，以及 L2 默认策略的本机记录。[L2 业务流程与 A2A 工作台实测](./L2业务流程与A2A工作台实测.md)
- 调整后的报文、状态、澄清和部署约定。[LNG 安全经验知识智能体接口清单（交互方式调整后）](<./LNG安全经验知识智能体接口清单(交互方式调整后).md>)
- 近期 HTTP 契约、探针范围和目标环境验收事项。[智能大脑联调接口与测试](./智能大脑联调接口与测试.md)
- 路由、状态、幂等和执行口径按当前源码复核。[HTTP 路由](../../../../app/a2a/router.py) · [消息模型](../../../../app/a2a/models.py) · [任务服务](../../../../app/a2a/service.py) · [问答与 L2 重试](../../../../app/query.py)
- 新版协议依据与迁移状态。[新版 A2A 接口标准](../../../architecture/大脑与智能体交互协议/（新）大脑接入异构智能体接口标准_A2A1.0稿.md) · [交互规范](../../../architecture/大脑与智能体交互协议/大脑接入异构智能体交互规范.md) · [迁移方案](./新版A2A协议迁移差异与一期实施方案.md)

## 本机测试脚本与执行顺序

从仓库根目录 `G:\实习工作\lng_fastapi` 使用 `.\.venv\Scripts\python.exe`。在服务端和客户端的 PowerShell 终端分别设置同一个临时 `A2A_BEARER_TOKEN`。接口基址采用 Agent Card 的 `supportedInterfaces[].url`，`A2A_PUBLIC_URL` 和 `--base-url` 均保留部署路径前缀。

### 1. 单接口探测

测试服务使用 `.venv` 中的 FastAPI、Uvicorn，客户端使用 `httpx`。真实检索还需已运行的本机 KingbaseES（`127.0.0.1:54321/lng_kb`）、Milvus（`127.0.0.1:19530/clause_chunks`）、对应 Python 驱动和可离线加载的 BGE-M3 缓存。通过 `OPENGAUSS_USER`、`OPENGAUSS_PASSWORD` 提供本机账号，连接按只读打开。自定义缓存路径用 `BGE_MODEL_PATH`，Milvus 启用鉴权时提供本机 `MILVUS_TOKEN`。在一个终端选空闲环回端口，以下以 `18763` 为例，单独挂载 A2A 路由并创建临时任务库。

```powershell
$env:A2A_PUBLIC_URL = 'http://127.0.0.1:18763/lng008-test'
$env:A2A_SQLITE_PATH = Join-Path ([IO.Path]::GetTempPath()) ('lng-a2a-' + [guid]::NewGuid().ToString('N') + '.sqlite')
@'
import os
from unittest.mock import patch
import uvicorn
from fastapi import FastAPI
from app import config
from app.a2a.router import mount_a2a

required = ('A2A_BEARER_TOKEN', 'OPENGAUSS_PASSWORD')
if not all(os.environ.get(name) for name in required):
    raise SystemExit('请先设置临时测试令牌和本机数据库口令')
os.environ.pop('PGSERVICE', None)
os.environ.update(
    PGHOSTADDR='127.0.0.1', OPENGAUSS_HOST='127.0.0.1', OPENGAUSS_PORT='54321', OPENGAUSS_DB='lng_kb',
    PGOPTIONS='-c default_transaction_read_only=on', MILVUS_URI='http://127.0.0.1:19530',
    NO_PROXY='127.0.0.1,localhost', no_grpc_proxy='127.0.0.1,localhost',
    HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
    LLM_BASE_URL='', LLM_API_KEY='', LLM_MODEL='', L2_PLANNER_PROVIDER='', L2_PLANNER_MODEL='',
    L2_PLANNER_ENABLED='true', L2_EXECUTOR_ENABLED='true',
)
with patch.object(config, '_load_dotenv', return_value=None):
    app = FastAPI()
    service = mount_a2a(app, config.load_settings())
    try:
        uvicorn.run(app, host='127.0.0.1', port=18763)
    finally:
        service.store.close()
'@ | .\.venv\Scripts\python.exe -B -X utf8 -
```

在客户端终端先匿名读取名片，再按本文报文逐个访问任务入口。

```powershell
$a2aBase = 'http://127.0.0.1:18763/lng008-test'
curl.exe --noproxy '*' --fail --silent --show-error "$a2aBase/.well-known/agent-card.json"
```

名片应声明 `safety_experience_kb`、`HTTP+JSON 1.0`、SSE 和 Bearer。任务请求带 `A2A-Version: 1.0` 和 Bearer，JSON 下发带 `Content-Type: application/json`。检查阻塞 Send、`returnImmediately` 下发后 Get 轮询、SSE 的首末帧和 Get 的完整产物、等待澄清后 Cancel。缺少或错误令牌应得 `401/UNAUTHENTICATED`，缺少或错误版本应得 `400/VERSION_NOT_SUPPORTED`，不存在的 Task 应得 `404/TASK_NOT_FOUND`。知识主问用测试库中可引用原文的问句。

### 2. 两条 HTTP CLI 烟测

```powershell
.\.venv\Scripts\python.exe -B -X utf8 scripts/run_brain_a2a.py --base-url $a2aBase --expect-status completed
.\.venv\Scripts\python.exe -B -X utf8 -m scripts.verify_brain_a2a --base-url $a2aBase --expect-l2-plan
```

- 独立脚本模拟大脑，检查名片、鉴权、版本和错误体、Send、SSE、Get、幂等重放、L2 计划、澄清续跑、分流和取消。`--expect-status completed` 与 `failed` 均执行 T08，分别检查阻塞 Send 和 SSE 的首份计划，各自允许 `llm` 或 `rule_fallback`。加 `--require-llm-plan` 后两份都必须是 `llm`，任一端为规则兜底即在 T08 退出 `1`。澄清和分流主问的 T08 不适用。脚本也支持 `A2A_BASE_URL` 和显式 `--token`，示例从环境读取令牌。[独立探针源码](../../../../scripts/run_brain_a2a.py)
- 仓库客户端验证主问 `answered`、1 至 5 条去重引用的 `leaf_id`、`quote`、`locator`、SSE 与 Get 的完整 Artifact 一致，并检查澄清重放、原任务续跑和取消。`--expect-l2-plan` 要求 SSE 出现 L2 计划，规则兜底可通过。L1 对照省略该参数。[仓库客户端核验源码](../../../../scripts/verify_brain_a2a.py)

两条 CLI 的 JSON 返回 `ok`。退出 `0` 表示检查通过，退出 `1` 时查 `failed_check` 及 `error`，退出 `2` 表示参数解析失败。T08 的 `executor_proven=false` 表示 HTTP 结果核验到计划发布这一层。烟测结束后在启动终端按 Ctrl+C 停止该测试服务。

### 3. 定向 L2 重试与降级回归

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider -q tests/test_brain_a2a_smoke.py tests/test_l2_a2a.py
```

这两组测试自带环回 HTTP 服务或内存 SQLite，使用替身计划、检索或故障注入，可独立于本机知识库运行。前者覆盖混合计划来源和严格模式，后者覆盖规划与执行重试、规划失败后继续执行规则计划、执行失败后走 L1，以及重试后只交付一份最终结果。`pytest` 退出 `0` 表示所选用例通过。[HTTP 烟测](../../../../tests/test_brain_a2a_smoke.py) · [L2 A2A 回归](../../../../tests/test_l2_a2a.py)

### 4. 查阅存档评测

从本机归档取得 Git 忽略的 `artifacts/eval/<批次>/`，先读 `summary.json` 的 `hit_questions`、`valid_questions`、`correct_total`、`returned_total` 和 `verified_current_citations`。再按 `question_id` 在同目录 `details.csv` 比对 `correct_leaf_ids`、`returned_leaf_ids` 和 `citation_audit`，需要核对 A2A 时打开 L2 批次的 `<资料>/interactions/<question_id>.json`。这些文件记录 2026-12-07 的十资料评测，本轮只读核对归档。[L2 汇总](../../../../artifacts/eval/team_current_full_10_20261207/summary.json) · [L1 汇总](../../../../artifacts/eval/team_l1_full_10_20261207/summary.json) · [检索效果报告](../../../archive/评测脚本/安全知识问答智能体检索执行路径及效果.md)

2026-12-08 环回实测中，Send 和 SSE 各有 3 条引用通过只读原文及定位回查，SSE 为 13 帧。两条常规 CLI 均退出 `0`，严格模型模式按预期在 T08 退出 `1`，定向回归通过 26 项及 4 个子测试。真实模型计划及大脑节点 6、7 的验收仍以目标环境为准。
